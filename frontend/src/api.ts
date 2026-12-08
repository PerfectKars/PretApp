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

export class ErreurApi extends Error {
  constructor(
    message: string,
    readonly statut?: number,
  ) {
    super(message);
  }
}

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
    throw new ErreurApi('API indisponible. Vérifiez que le serveur est lancé.');
  }
  if (reponse.status === 204) return undefined as T;
  const corps: unknown = await reponse.json().catch(() => null);
  if (!reponse.ok) {
    throw new ErreurApi(messageDe(corps, reponse.status), reponse.status);
  }
  return corps as T;
}

export function messageErreur(erreur: unknown): string {
  return erreur instanceof Error ? erreur.message : 'Erreur inattendue.';
}
