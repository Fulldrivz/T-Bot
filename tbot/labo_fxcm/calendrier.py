"""Calendrier de session DECLARE : fuseau IANA, fermetures en donnees, plage de validite.

Fail-closed : un jour hors de la plage declaree n'est jamais suppose ouvert, une heure
locale inexistante ou ambigue (transition d'heure) n'est jamais resolue en silence.
Ce calendrier decrit une session cash ; le calendrier du COURTIER (horaires CFD) est
un second calendrier, distinct, a declarer quand les conditions du compte seront relevees.
Bibliotheque standard seulement ; aucune I/O ; aucun import du moteur.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MILLISECONDE = timedelta(milliseconds=1)


@dataclass(frozen=True, slots=True)
class CalendrierSession:
    fuseau: str
    ouverture: time
    fermeture: time
    jours_fermes_hebdo: frozenset[int]
    dates_fermees: frozenset[date]
    validite_debut: date
    validite_fin: date
    fermetures_anticipees: frozenset[tuple[date, time]] = frozenset()
    """Demi-seances DECLAREES : (jour, heure locale de fermeture anticipee). Un jour non
    declare est suppose a session complete : c'est a la declaration d'etre exhaustive."""

    def __post_init__(self) -> None:
        try:
            ZoneInfo(self.fuseau)
        except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
            raise ValueError(f"fuseau IANA inconnu : {self.fuseau!r}") from exc
        _heure_locale_naive(self.ouverture)
        _heure_locale_naive(self.fermeture)
        if self.ouverture >= self.fermeture:
            raise ValueError("ouverture doit preceder strictement fermeture")
        if self.validite_debut > self.validite_fin:
            raise ValueError("plage de validite inversee")
        if not set(self.jours_fermes_hebdo) <= set(range(7)):
            raise ValueError("jours_fermes_hebdo doit etre inclus dans 0 (lundi) .. 6 (dimanche)")
        for jour in self.dates_fermees:
            if not self.validite_debut <= jour <= self.validite_fin:
                raise ValueError(f"date fermee hors de la plage de validite : {jour}")
        _verifier_fermetures_anticipees(self)


def _verifier_fermetures_anticipees(cal: "CalendrierSession") -> None:
    jours_vus: set[date] = set()
    for jour, heure in cal.fermetures_anticipees:
        _heure_locale_naive(heure)
        if not cal.validite_debut <= jour <= cal.validite_fin:
            raise ValueError(f"fermeture anticipee hors de la plage de validite : {jour}")
        if jour in cal.dates_fermees:
            raise ValueError(f"fermeture anticipee sur une date deja fermee : {jour}")
        if not cal.ouverture < heure < cal.fermeture:
            raise ValueError(f"fermeture anticipee hors de la session : {jour} {heure}")
        if jour in jours_vus:
            raise ValueError(f"fermeture anticipee declaree deux fois : {jour}")
        jours_vus.add(jour)


def _fermeture_du_jour(cal: "CalendrierSession", jour: date) -> time:
    for date_, heure in cal.fermetures_anticipees:
        if date_ == jour:
            return heure
    return cal.fermeture


def _heure_locale_naive(heure: time) -> None:
    if not isinstance(heure, time) or heure.tzinfo is not None:
        raise ValueError("heure locale naive attendue (sans fuseau)")


def _dans_validite(cal: CalendrierSession, jour: date) -> None:
    if not isinstance(jour, date) or isinstance(jour, datetime):
        raise ValueError("date calendaire attendue")
    if not cal.validite_debut <= jour <= cal.validite_fin:
        raise ValueError(f"{jour} hors de la plage de validite declaree")


def jour_admissible(cal: CalendrierSession, jour: date) -> bool:
    """Vrai si le jour est un jour de session : ni ferme hebdomadairement, ni declare ferme."""
    _dans_validite(cal, jour)
    return jour.weekday() not in cal.jours_fermes_hebdo and jour not in cal.dates_fermees


def _instant_utc_ms(cal: CalendrierSession, jour: date, heure: time) -> int:
    """Millisecondes UTC d'une heure locale ; LEVE si elle n'existe pas ou est ambigue."""
    fuseau = ZoneInfo(cal.fuseau)
    local = datetime.combine(jour, heure, fuseau)
    en_utc = local.astimezone(UTC)
    if en_utc.astimezone(fuseau).replace(tzinfo=None) != datetime.combine(jour, heure):
        raise ValueError(f"heure locale inexistante (transition d'heure) : {jour} {heure}")
    if local.replace(fold=1).utcoffset() != local.utcoffset():
        raise ValueError(f"heure locale ambigue (transition d'heure) : {jour} {heure}")
    return (en_utc - _EPOCH) // _MILLISECONDE


def fenetre_utc(cal: CalendrierSession, jour: date, debut: time, fin: time) -> tuple[int, int]:
    """Bornes UTC (ms) d'une fenetre locale [debut, fin) contenue dans la session du jour."""
    _dans_validite(cal, jour)
    _heure_locale_naive(debut)
    _heure_locale_naive(fin)
    if not jour_admissible(cal, jour):
        raise ValueError(f"{jour} n'est pas un jour admissible de ce calendrier")
    if fin <= debut:
        raise ValueError("fin doit suivre strictement debut")
    if debut < cal.ouverture or fin > _fermeture_du_jour(cal, jour):
        raise ValueError("fenetre hors de la session declaree (ou de sa fermeture anticipee)")
    return _instant_utc_ms(cal, jour, debut), _instant_utc_ms(cal, jour, fin)


def jours_admissibles(cal: CalendrierSession, debut: date, fin: date) -> list[date]:
    """Jours de session de debut a fin inclus, dans l'ordre ; bornes dans la validite."""
    _dans_validite(cal, debut)
    _dans_validite(cal, fin)
    if fin < debut:
        raise ValueError("fin doit etre posterieure ou egale a debut")
    jours, courant = [], debut
    while courant <= fin:
        if jour_admissible(cal, courant):
            jours.append(courant)
        courant += timedelta(days=1)
    return jours
