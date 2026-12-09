def pytest_configure(config):
    config.addinivalue_line("markers", "slow: long simulations, run by make test-slow instead of make test")
