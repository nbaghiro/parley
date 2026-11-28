from app.settings import DEV_SECRET_KEY, Settings


def production(**overrides: str) -> Settings:
    values = {
        "environment": "production",
        "secret_key": "x" * 48,
        "app_url": "https://parley.example",
        "api_url": "https://api.parley.example",
    }
    values.update(overrides)
    return Settings.model_validate(values)


def test_local_defaults_are_accepted() -> None:
    assert Settings(environment="local").production_errors() == []


def test_production_with_real_values_is_accepted() -> None:
    assert production().production_errors() == []


def test_production_refuses_the_development_secret() -> None:
    errors = production(secret_key=DEV_SECRET_KEY).production_errors()
    assert any("SECRET_KEY" in e for e in errors)


def test_production_refuses_a_short_secret() -> None:
    errors = production(secret_key="short").production_errors()
    assert any("SECRET_KEY" in e for e in errors)


def test_production_refuses_plain_http() -> None:
    errors = production(app_url="http://parley.example", api_url="http://api").production_errors()
    assert len(errors) == 2


def test_defaults_use_the_parley_ports() -> None:
    s = Settings(_env_file=None)
    assert ":8032/" in s.database_url
    assert s.app_url == "http://localhost:8030"
    assert s.api_url == "http://localhost:8031"
    assert s.smtp_port == 8035


def test_a_blank_secret_key_falls_back_to_the_development_key() -> None:
    assert Settings(_env_file=None, secret_key="").secret_key == DEV_SECRET_KEY
    errors = production(secret_key="").production_errors()
    assert any("SECRET_KEY" in e for e in errors)
