"""Hash des mots de passe : Argon2id via argon2-cffi, sans cryptographie maison."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

# Paramètres par défaut d'argon2-cffi (Argon2id, sel aléatoire inclus dans le hash).
_hasheur = PasswordHasher()
# Hash d'un mot de passe jeté : sert à dépenser le même temps de calcul quand
# l'e-mail n'existe pas, pour ne pas révéler les comptes par le temps de réponse.
_HASH_LEURRE = _hasheur.hash("leurre-sans-compte")


def hacher(mot_de_passe: str) -> str:
    return _hasheur.hash(mot_de_passe)


def verifier(mot_de_passe: str, hash_stocke: str | None) -> bool:
    """Vrai si le mot de passe correspond. Un hash absent ou illisible (compte
    fictif sans mot de passe, valeur `!`) ne correspond jamais, mais coûte le même
    temps de calcul."""
    try:
        return _hasheur.verify(hash_stocke or "", mot_de_passe)
    except (VerifyMismatchError, InvalidHashError):
        if hash_stocke is None or not hash_stocke.startswith("$argon2"):
            _verifier_leurre(mot_de_passe)
        return False


def _verifier_leurre(mot_de_passe: str) -> None:
    try:
        _hasheur.verify(_HASH_LEURRE, mot_de_passe)
    except VerifyMismatchError:
        pass


def a_rehacher(hash_stocke: str) -> bool:
    """Vrai si le hash date de paramètres plus faibles que les actuels."""
    return _hasheur.check_needs_rehash(hash_stocke)
