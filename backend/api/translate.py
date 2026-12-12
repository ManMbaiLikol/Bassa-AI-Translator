import logging
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from backend.rate_limit import limiter, _auth_key, _translate_limit

logger = logging.getLogger(__name__)

from backend.database import get_db
from backend.models.history import TranslationHistory
from backend.models.user import User, UserRole
from backend.schemas.translate import TranslateRequest, TranslateResponse, TranslateFeedback
from backend.engine.base import TranslationEngine
from backend.services.auth_service import get_optional_user, require_role

router = APIRouter(prefix="/api", tags=["translate"])

# Registre des moteurs disponibles et moteur par défaut
_engines: dict[str, TranslationEngine] = {}
_default_engine_type: str = "dictionary"


def register_engine(engine_type: str, engine: TranslationEngine) -> None:
    """Enregistre un moteur de traduction sous un nom donné."""
    _engines[engine_type] = engine


def set_default_engine(engine_type: str) -> None:
    """Définit le moteur utilisé quand la requête ne précise pas engine_type."""
    global _default_engine_type
    _default_engine_type = engine_type


def get_engine(engine_type: str | None = None) -> TranslationEngine:
    """Retourne le moteur demandé, ou le moteur par défaut."""
    key = engine_type or _default_engine_type
    if engine_type is not None:
        return _engines.get(key)
    return _engines.get(key) or _engines.get("dictionary")


@router.get("/translate/engines")
def available_engines():
    """Expose actual selectable engines, not provider configuration or secrets."""
    return {"available": sorted(_engines), "default": _default_engine_type}


@router.post("/translate", response_model=TranslateResponse)
@limiter.limit(_translate_limit, key_func=_auth_key)
def translate(
    request: Request,
    data: TranslateRequest,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    if not _engines:
        raise HTTPException(status_code=503, detail="Aucun moteur de traduction initialisé")
    if data.source_language not in ("fr", "en", "bas"):
        raise HTTPException(status_code=400, detail="source_language doit être 'fr', 'en' ou 'bas'")
    if not data.text.strip():
        raise HTTPException(status_code=400, detail="Le texte ne peut pas être vide")
    if len(data.text) > 5000:
        raise HTTPException(status_code=400, detail="Texte trop long (max 5000 caractères)")

    # Seul le dictionnaire prend actuellement en charge le sens bàsàa → français.
    engine = _engines.get("dictionary") if data.source_language == "bas" else get_engine(data.engine_type)
    if engine is None:
        raise HTTPException(status_code=503, detail="Ce moteur de traduction n’est pas disponible. Choisis Auto ou Dictionnaire.")

    result = engine.translate(data.text, data.source_language)

    # Enregistrer dans l'historique (utilisateur connecté ou anonyme).
    # db.flush() déclenche l'INSERT et populé entry.id sans ouvrir une transaction
    # supplémentaire ; db.commit() finalise. On évite ainsi db.refresh() qui ferait
    # un SELECT inutile juste pour récupérer l'id.
    entry = TranslationHistory(
        user_id=user.id if user else None,
        source_language=result.source_language,
        source_text=result.source_text,
        translated_text=result.translated_text,
        engine=result.engine,
        confidence=result.confidence if result.confidence > 0 else None,
    )
    db.add(entry)
    db.flush()
    history_id = entry.id
    db.commit()

    return TranslateResponse(
        source_text=result.source_text,
        translated_text=result.translated_text,
        source_language=result.source_language,
        confidence=result.confidence,
        word_translations=[
            {"source": w.source, "translated": w.translated, "found": w.found}
            for w in result.word_translations
        ],
        warnings=result.warnings,
        verified_alternatives=result.verified_alternatives,
        engine=result.engine,
        history_id=history_id,
    )


def _do_reload():
    """Recharge tous les moteurs en arrière-plan."""
    for engine_type, engine in _engines.items():
        try:
            engine.reload()
            logger.info("Moteur '%s' rechargé avec succès.", engine_type)
        except Exception as exc:
            logger.error("Erreur rechargement moteur '%s': %s", engine_type, exc)


@router.post("/translate/reload")
def reload_engines(
    background_tasks: BackgroundTasks,
    _user: User = Depends(require_role(UserRole.reviewer, UserRole.admin)),
):
    """Lance le rechargement de tous les moteurs en arrière-plan. Nécessite reviewer+."""
    if not _engines:
        raise HTTPException(status_code=503, detail="Aucun moteur de traduction initialisé")
    background_tasks.add_task(_do_reload)
    return {
        "status": "accepted",
        "message": "Rechargement lancé en arrière-plan",
        "engines": list(_engines.keys()),
    }


@router.post("/translate/feedback")
def translate_feedback(
    data: TranslateFeedback,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    """Soumet l'évaluation au circuit de relecture, sans écrire dans le corpus."""
    from backend.models.contribution import Contribution, ContributionStatus, ContributionType
    from backend.models.corpus import CorpusPair

    if not data.add_to_corpus:
        return {"status": "ok"}
    if not user:
        raise HTTPException(status_code=401, detail="Connexion requise pour contribuer au corpus")

    history = db.query(TranslationHistory).filter(
        TranslationHistory.id == data.history_id,
        TranslationHistory.user_id == user.id,
    ).first()
    if not history:
        raise HTTPException(status_code=404, detail="Traduction introuvable")

    corrected = (data.corrected_text or "").strip()
    if data.corrected_text is not None and not corrected:
        raise HTTPException(status_code=422, detail="La correction ne peut pas être vide")
    target_text = corrected if data.corrected_text is not None else history.translated_text.strip()
    if not target_text or len(target_text) > 5000:
        raise HTTPException(status_code=422, detail="Le texte proposé doit contenir de 1 à 5000 caractères")

    # Le corpus est stocké dans le sens français/anglais → bàsàa.
    if history.source_language == "bas":
        source_language = "fr"
        source_text, bassa_text = target_text, history.source_text.strip()
    else:
        source_language = history.source_language
        source_text, bassa_text = history.source_text.strip(), target_text

    # Certaines collations MySQL ignorent les accents. Garder les tons distincts
    # en vérifiant aussi l'égalité exacte des deux textes côté Python.
    existing_pairs = db.query(CorpusPair).filter_by(
        source_language=source_language, source_text=source_text,
        bassa_text=bassa_text, is_verified=True,
    )
    for pair in existing_pairs:
        if (pair.source_text, pair.bassa_text) == (source_text, bassa_text):
            return {"status": "already_exists", "pair_id": pair.id}

    pending = db.query(Contribution).filter_by(
        contributor_id=user.id, type=ContributionType.corpus,
        source_language=source_language, source_text=source_text, bassa_text=bassa_text,
    ).filter(Contribution.status.in_((ContributionStatus.submitted, ContributionStatus.under_review)))
    for contribution in pending:
        if (contribution.source_text, contribution.bassa_text) == (source_text, bassa_text):
            return {"status": "pending_review", "contribution_id": contribution.id}

    contribution = Contribution(
        contributor_id=user.id,
        type=ContributionType.corpus,
        source_language=source_language,
        source_text=source_text,
        bassa_text=bassa_text,
        notes="Correction proposée depuis le traducteur." if corrected
        else "Traduction proposée pour validation depuis le traducteur.",
    )
    db.add(contribution)
    db.commit()
    db.refresh(contribution)
    return {"status": "pending_review", "contribution_id": contribution.id}


@router.get("/translate/engines")
def list_engines():
    """Liste les moteurs disponibles et le moteur par défaut."""
    return {
        "default": _default_engine_type,
        "available": list(_engines.keys()),
    }
