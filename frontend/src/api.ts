// Seul point de passage vers l'API : en-têtes, délai maximal et messages d'erreur.

export type Utilisateur = {
  id: number;
  role: 'emprunteur' | 'responsable';
  prenom: string;
  nom: string;
  email: string;
};

export type Equipement = {
  id: number;
  nom: string;
  description: string | null;
};

export type Statut =
  | 'pending'
  | 'approved'
  | 'rejected'
  | 'cancelled'
  | 'collected'
  | 'returned';

export type Reservation = {
  id: number;
  equipement_nom: string;
  emprunteur_nom: string;
  debut: string;
  fin: string;
  statut: Statut;
  retire_le: string | null;
  rendu_le: string | null;
  en_retard: boolean;
};

// FastAPI renvoie `detail` en texte, ou en liste pour les erreurs de validation.
function messageDe(corps: unknown, statut: number): string {
  const detail = (corps as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((e: { msg: string }) => e.msg.replace(/^Value error, /, ''))
      .join(' ');
  }
  return `Erreur du serveur (${statut}). Réessayez dans un instant.`;
}

// Jeton expiré ou révoqué, quel que soit l'écran : l'application est prévenue.
let sessionRefusee: (() => void) | undefined;
export function surSessionRefusee(rappel: () => void) {
  sessionRefusee = rappel;
}

export async function appel<T>(
  chemin: string,
  options: { methode?: 'GET' | 'POST'; corps?: object; jeton?: string } = {},
): Promise<T> {
  const entetes: Record<string, string> = {};
  if (options.corps) entetes['Content-Type'] = 'application/json';
  if (options.jeton) entetes.Authorization = `Bearer ${options.jeton}`;

  let reponse: Response;
  try {
    reponse = await fetch(`/api${chemin}`, {
      method: options.methode ?? 'GET',
      headers: entetes,
      body: options.corps && JSON.stringify(options.corps),
      signal: AbortSignal.timeout(5000),
    });
  } catch {
    throw new Error('API indisponible. Vérifiez que le serveur est lancé.');
  }
  if (reponse.status === 204) return undefined as T;
  const corps: unknown = await reponse.json().catch(() => null);
  if (!reponse.ok) {
    if (reponse.status === 401 && options.jeton) sessionRefusee?.();
    throw new Error(messageDe(corps, reponse.status));
  }
  return corps as T;
}

export function messageErreur(erreur: unknown): string {
  return erreur instanceof Error ? erreur.message : 'Erreur inattendue.';
}
