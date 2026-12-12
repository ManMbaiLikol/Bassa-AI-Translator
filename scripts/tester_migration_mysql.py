"""Vérifie la régression sur une DB MySQL locale dédiée, jamais en production."""
import sys
from sqlalchemy.engine import make_url
from backend.config import settings

url = make_url(settings.DATABASE_URL)
if (url.get_backend_name() != "mysql" or url.host not in {"localhost", "127.0.0.1"}
        or url.database != "bassa_smoke"):
    raise SystemExit("Utiliser exclusivement la base MySQL locale bassa_smoke.")
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DataError
from backend.database import engine, SessionLocal
from backend.main import app
from backend.models.dictionary import DictionaryEntry

with engine.connect() as conn:
    print("Database:",conn.scalar(text("SELECT VERSION()")))
    sqlmode=conn.scalar(text("SELECT @@SESSION.sql_mode"))
    assert "STRICT_TRANS_TABLES" in sqlmode
    size=conn.scalar(text("SELECT CHARACTER_MAXIMUM_LENGTH FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='translation_history' AND COLUMN_NAME='source_language'"))
    print("Length:",size)

mode=sys.argv[1]
if mode=="before":
    with SessionLocal.begin() as db:
        db.add_all([DictionaryEntry(source_language="fr",source_word=fr,bassa_word=bas,is_verified=True)
            for fr,bas in [("j'ai faim","Djal I Gwé me"),("voici","ìni"),("ma","yáêm"),("femme","muda")]])
    assert size==2

with TestClient(app) as client:
    assert client.get("/api/health").json()=={"status":"ok"}
    assert client.get("/").status_code==200
    def translate(phrase,lang="fr"):
        return client.post("/api/translate",json={"text":phrase,"source_language":lang,"engine_type":"dictionary"})
    if mode=="before":
        old=translate("J'ai faim")
        assert old.status_code==200 and old.json()["translated_text"]=="Djal I Gwé me"
        print("Before existing historical id:",old.json()["history_id"])
        try:
            translate("Djal I Gwé me","bas")
        except DataError as error:
            detail=error.orig.args
            assert detail[0]==1406 and "source_language" in detail[1], detail
            print("Reproduced before:",detail)
        else:
            raise AssertionError("Expected MySQL to reject the 3-letter language code")
    else:
        assert size==3
        for phrase in ("J'ai faim","J’ai faim","Jʼai faim"):
            response=translate(phrase)
            assert response.status_code==200 and response.json()["translated_text"]=="Djal I Gwé me"
            print(response.status_code, phrase, "=>", response.json()["translated_text"])
        response=translate("Djal I Gwé me","bas")
        assert response.status_code==200 and response.json()["translated_text"]=="j'ai faim"
        reverse_id=response.json()["history_id"]
        print(response.status_code,"Djal I Gwé me =>",response.json()["translated_text"])
        response=translate("Voici ma femme")
        assert response.status_code==200 and any("mot à mot" in msg for msg in response.json()["warnings"])
        print(response.status_code,response.json()["warnings"])
        with engine.connect() as conn:
            history=conn.execute(text("SELECT id,source_language,source_text FROM translation_history ORDER BY id")).all()
            assert history[0]==(1,"fr","J'ai faim")
            assert (reverse_id,"bas","Djal I Gwé me") in history
            assert conn.execute(text("SHOW INDEX FROM translation_history WHERE Key_name='ix_translation_history_source_language'")).first()
            print("Preserved original French row and index; new reverse history row:",reverse_id)
