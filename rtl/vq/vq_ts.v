// Tree-structured vector quantizer: a greedy descent through a BRANCH-ary tree
// of centroids, BRANCH*LEVELS distance evaluations instead of CB_SIZE.
// Greedy, so it finds the nearest codeword only when the tree is well formed.
module vq_ts #(
    parameter integer CB_SIZE = 256,  // Leaf count == number of representable indices
    parameter integer VEC_DIM = 16,   // Vector dimension (elements per vector)
    parameter integer WIDTH   = 16,
    parameter integer BRANCH  = 2,    // Children per node (power of two, >= 2)
    parameter integer LANES   = 1,    // Candidates evaluated per cycle (divides BRANCH)
    parameter integer M       = 0,    // ssd_block output pipeline depth
    // Cycles from cb_addr_out to its cb_data_in: 0 for an asynchronous ROM,
    // 1 for a memory with a registered read (e.g. a BRAM), ...
    parameter integer CB_LATENCY = 0,
    // Derived; a parameter only so the port list can use it.
    parameter integer _TREE_NODES = (BRANCH > 1) ? (BRANCH * (CB_SIZE - 1)) / (BRANCH - 1) : 1
) (
    input wire clk,
    input wire rst,
    input wire en,

    input wire signed [VEC_DIM*WIDTH-1:0] vec_in,
    output wire [$clog2(CB_SIZE)-1:0] index_out,
    output wire index_valid_out,
    input wire signed [LANES*VEC_DIM*WIDTH-1:0] cb_data_in,
    output wire [$clog2(_TREE_NODES)-1:0] cb_addr_out,
    // Read enable for a CB_LATENCY > 0 memory: it must hold its output while
    // en is low, as the core's own registers do.
    output wire cb_en_out
);
  // Levels are serial -- level l+1's addresses need level l's winner -- so M
  // and CB_LATENCY sit inside the loop: LEVELS*(BRANCH/LANES + M + CB_LATENCY)
  // cycles per query.
  localparam integer SSD_WIDTH = 2 * (WIDTH + 1) + $clog2(VEC_DIM);
  // Clamped so an illegal BRANCH or LANES reaches the guards below.
  localparam integer LEVELS    = (BRANCH > 1) ? $clog2(CB_SIZE) / $clog2(BRANCH) : 1;
  localparam integer BATCHES   = (LANES > 0) ? BRANCH / LANES : 1;   // cycles to sweep one level
  localparam integer IDX_W     = $clog2(CB_SIZE);
  localparam integer ADDR_W    = $clog2(_TREE_NODES);
  localparam integer LEVEL_W   = $clog2(LEVELS + 1);
  localparam integer BATCH_W   = $clog2(BATCHES + 1);

  // Parameter checks: an illegal value instantiates a module that does not
  // exist, so elaboration fails in every tool; the module name is the message.
  generate
    if (BRANCH < 2 || (BRANCH & (BRANCH - 1)) != 0) begin : g_invalid_branch
      ERROR_vq_ts_BRANCH_must_be_a_power_of_two_and_ge_2 u_param_error ();
    end

    if (CB_SIZE < BRANCH || (CB_SIZE & (CB_SIZE - 1)) != 0) begin : g_invalid_cb_size
      ERROR_vq_ts_CB_SIZE_must_be_a_power_of_two_and_ge_BRANCH u_param_error ();
    end

    // CB_SIZE == BRANCH^LEVELS: the tree must be complete.
    if (BRANCH > 1 && $clog2(CB_SIZE) % $clog2(BRANCH) != 0) begin : g_invalid_depth
      ERROR_vq_ts_CB_SIZE_must_be_an_exact_power_of_BRANCH u_param_error ();
    end

    if (LANES < 1 || BRANCH % (LANES > 0 ? LANES : 1) != 0) begin : g_invalid_lanes
      ERROR_vq_ts_LANES_must_divide_BRANCH u_param_error ();
    end

    if (VEC_DIM < 1) begin : g_invalid_vec_dim
      ERROR_vq_ts_VEC_DIM_must_be_ge_1 u_param_error ();
    end

    if (WIDTH < 2) begin : g_invalid_width
      ERROR_vq_ts_WIDTH_must_be_ge_2 u_param_error ();
    end

    if (M < 0) begin : g_invalid_m
      ERROR_vq_ts_M_must_be_ge_0 u_param_error ();
    end

    if (CB_LATENCY < 0) begin : g_invalid_cb_latency
      ERROR_vq_ts_CB_LATENCY_must_be_ge_0 u_param_error ();
    end

    if (_TREE_NODES != (BRANCH * (CB_SIZE - 1)) / (BRANCH > 1 ? BRANCH - 1 : 1)) begin : g_invalid_tree_nodes
      ERROR_vq_ts_TREE_NODES_is_derived_do_not_override u_param_error ();
    end
  endgenerate

  // Codebook is level-major: level l holds BRANCH^(l+1) centroids at offset
  // LEVEL_BASE(l), so the tree stores TREE_NODES vectors, ~2x a flat codebook.
  reg [  LEVEL_W-1:0] level;        // level currently being fed
  reg [  BATCH_W-1:0] batch;        // batch within that level
  reg [    IDX_W-1:0] path;         // within-level index chosen so far
  reg [   ADDR_W-1:0] level_base;   // flat offset of the level being fed
  reg [   ADDR_W-1:0] level_size;   // BRANCH^(level+1)
  reg                 feeding_done; // every batch of this level has been fed
  reg                 done;         // the whole descent has finished

  reg signed [SSD_WIDTH-1:0] best_ssd_reg;
  reg [        IDX_W-1:0]    best_index_reg;

  // Declared before the always block: iverilog 13 needs the declaration first.
  wire [LANES*SSD_WIDTH-1:0]  ssd;
  wire signed [SSD_WIDTH-1:0] batch_min_ssd;
  wire [        IDX_W-1:0]    batch_min_index;
  wire                        ssd_valid_delayed;
  wire [LANES*SSD_WIDTH-1:0]  ssd_delayed;
  wire [        IDX_W-1:0]    base_index_delayed;
  wire                        last_of_level_delayed;

  // Real candidates this cycle, rather than waiting for the pipeline to drain.
  wire feeding       = !done && !feeding_done;
  wire last_of_level = (batch == BATCHES - 1);
  // First candidate of this batch. The winner's index *is* the next path.
  wire [IDX_W-1:0] batch_base = path * BRANCH + batch * LANES;

  // The level ends when its last batch leaves the ssd pipeline...
  wire level_done = ssd_valid_delayed && last_of_level_delayed;
  // ...counting that batch's own minimum, not yet folded into best_*_reg.
  wire take_batch = ssd_valid_delayed && (batch_min_ssd < best_ssd_reg);
  wire [IDX_W-1:0] level_winner = take_batch ? batch_min_index : best_index_reg;

  always @(posedge clk) begin
    if (rst) begin
      level          <= {LEVEL_W{1'b0}};
      batch          <= {BATCH_W{1'b0}};
      path           <= {IDX_W{1'b0}};
      level_base     <= {ADDR_W{1'b0}};
      level_size     <= BRANCH;
      feeding_done   <= 1'b0;
      done           <= 1'b0;
      best_ssd_reg   <= {1'b0, {SSD_WIDTH - 1{1'b1}}};  // Max signed value
      best_index_reg <= {IDX_W{1'b0}};
    end else if (en && !done) begin
      // One batch of candidates per cycle until the level is exhausted.
      if (feeding) begin
        if (last_of_level) feeding_done <= 1'b1;
        else batch <= batch + 1'b1;
      end

      // Running best, updated as batches leave the pipeline.
      if (take_batch) begin
        best_ssd_reg   <= batch_min_ssd;
        best_index_reg <= batch_min_index;
      end

      // Descend: the winner becomes the path, then restart on the next level.
      if (level_done) begin
        path           <= level_winner;
        best_ssd_reg   <= {1'b0, {SSD_WIDTH - 1{1'b1}}};
        best_index_reg <= {IDX_W{1'b0}};
        batch          <= {BATCH_W{1'b0}};
        feeding_done   <= 1'b0;
        if (level == LEVELS - 1) begin
          done <= 1'b1;
        end else begin
          level      <= level + 1'b1;
          level_base <= level_base + level_size;
          level_size <= level_size * BRANCH;
        end
      end
    end
  end

  assign index_out       = path;
  assign index_valid_out = done;
  assign cb_addr_out     = level_base + batch_base;
  assign cb_en_out       = en;

  // The codebook answers an address CB_LATENCY cycles later: delay the batch's
  // tag (valid, first candidate index, last of level) to meet its data.
  wire             tag_valid;
  wire [IDX_W-1:0] tag_base;
  wire             tag_last;
  pipeline #(
      .WIDTH(IDX_W + 2),
      .DELAY(CB_LATENCY > 0 ? CB_LATENCY : 0)
  ) u_cb_latency (
      .clk(clk), .rst(rst), .en(en),
      .data_in ({feeding, batch_base, last_of_level}),
      .data_out({tag_valid, tag_base, tag_last})
  );

  vq_ssd_block #(
      .VEC_DIM(VEC_DIM),
      .WIDTH  (WIDTH),
      .LANES  (LANES)
  ) ssd_inst (
      .data_in   (vec_in),
      .cb_data_in(cb_data_in),
      .ssd_out   (ssd)
  );

  vq_min_block #(
      .VEC_DIM(VEC_DIM),
      .WIDTH  (WIDTH),
      .LANES  (LANES),
      .CB_SIZE(CB_SIZE)
  ) min_inst (
      .ssd_in       (ssd_delayed),
      .base_index_in(base_index_delayed),
      .min_index_out(batch_min_index),
      .min_ssd_out  (batch_min_ssd)
  );

  pipeline #(
      .WIDTH(LANES * SSD_WIDTH + 1 + IDX_W + 1),  // ssd + valid + base + last
      .DELAY(M)
  ) pipeline (
      .clk(clk), .rst(rst), .en(en),
      .data_in ({ssd, tag_valid, tag_base, tag_last}),
      .data_out({ssd_delayed, ssd_valid_delayed, base_index_delayed,
                 last_of_level_delayed})
  );
endmodule
