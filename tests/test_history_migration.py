import io

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, String, create_engine, inspect, text

from backend.models.history import TranslationHistory
from backend.models.user import User

from backend.config import settings

PREVIOUS = "0003_add_bassa_normalized"
REVISION = "0004_history_bas_language"


def test_history_upgrade_preserves_existing_rows_and_language_index(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migration.sqlite'}"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    config = Config("alembic.ini")
    # The historical initial migration uses NOW() in MySQL syntax.
    # Recreate the relevant legacy schema only, then run the real upgrade.
    metadata = MetaData()
    User.__table__.to_metadata(metadata)
    old_history = TranslationHistory.__table__.to_metadata(metadata)
    old_history.c.source_language.type = String(2)
    metadata.create_all(create_engine(url))
    command.stamp(config, PREVIOUS)
    with create_engine(url).begin() as connection:
        history_columns = lambda: {
            col["name"]: col for col in inspect(connection).get_columns("translation_history")
        }
        assert history_columns()["source_language"]["type"].length == 2
        insert = text(
            "INSERT INTO translation_history "
            "(source_language, source_text, translated_text, engine) "
            "VALUES (:lang, :source, :target, 'dictionary')"
        )
        connection.execute(insert, dict(lang="fr", source="J'ai faim", target="Djal I Gwé me"))
    command.upgrade(config, "head")
    with create_engine(url).begin() as connection:
        assert history_columns()["source_language"]["type"].length == 3
        assert "ix_translation_history_source_language" in {
            i["name"] for i in inspect(connection).get_indexes("translation_history")
        }
        connection.execute(insert, dict(lang="bas", source="Djal I Gwé me", target="j'ai faim"))
        assert connection.execute(text(
            "SELECT source_language, translated_text FROM translation_history ORDER BY id"
        )).all() == [("fr", "Djal I Gwé me"), ("bas", "j'ai faim")]
    with pytest.raises(RuntimeError, match="three-letter codes"):
        command.downgrade(config, PREVIOUS)


def test_railway_mysql_upgrade_widens_column_without_rebuilding(monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", "mysql+pymysql://example/bassa")
    output = io.StringIO()
    config = Config("alembic.ini", output_buffer=output)
    command.upgrade(config, f"{PREVIOUS}:{REVISION}", sql=True)
    sql = output.getvalue()
    assert "ALTER TABLE translation_history MODIFY source_language VARCHAR(3) NOT NULL" in sql
    assert "DROP TABLE" not in sql



def test_mysql_fresh_schema_does_not_recreate_grammar_index(monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", "mysql+pymysql://example/bassa")
    output = io.StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=output), "head", sql=True)
    sql = output.getvalue()
    assert "CREATE TABLE IF NOT EXISTS grammatical_rules" in sql
    assert sql.count("CREATE INDEX ix_grammatical_rules_id") == 1
