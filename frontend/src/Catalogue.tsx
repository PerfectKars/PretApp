import { useCallback, useState, type FormEvent } from 'react';
import { appel, messageErreur, type Equipement } from './api';
import { useDonnees } from './useDonnees';

type Props = {
  // Absent pour un visiteur ou un responsable : le catalogue reste consultable.
  jeton?: string;
  onDemande?: () => void;
};

export function Catalogue({ jeton, onDemande }: Props) {
  const charger = useCallback(() => appel<Equipement[]>('/equipements'), []);
  const { donnees, erreur, recharger } = useDonnees(charger);
  const [choisi, setChoisi] = useState<number>();
  const [confirmation, setConfirmation] = useState('');

  return (
    <section aria-labelledby="titre-catalogue">
      <h2 id="titre-catalogue">Catalogue</h2>
      <p role="status" className="confirmation">
        {confirmation}
      </p>
      {erreur && (
        <p role="alert">
          {erreur}{' '}
          <button type="button" onClick={recharger}>
            Réessayer
          </button>
        </p>
      )}
      {!donnees && !erreur && <p>Chargement du catalogue…</p>}
      {donnees?.length === 0 && <p>Aucun équipement à prêter.</p>}
      <ul className="cartes">
        {donnees?.map((equipement) => (
          <li key={equipement.id}>
            <h3>{equipement.nom}</h3>
            {equipement.description && <p>{equipement.description}</p>}
            {jeton &&
              (choisi === equipement.id ? (
                <Demande
                  jeton={jeton}
                  equipement={equipement}
                  onAnnuler={() => setChoisi(undefined)}
                  onEnvoyee={() => {
                    setChoisi(undefined);
                    setConfirmation(
                      `Demande envoyée pour « ${equipement.nom} ». Un responsable doit la valider.`,
                    );
                    onDemande?.();
                  }}
                />
              ) : (
                <button
                  type="button"
                  aria-label={`Réserver : ${equipement.nom}`}
                  onClick={() => {
                    setChoisi(equipement.id);
                    setConfirmation('');
                  }}
                >
                  Réserver
                </button>
              ))}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Demande({
  jeton,
  equipement,
  onEnvoyee,
  onAnnuler,
}: {
  jeton: string;
  equipement: Equipement;
  onEnvoyee: () => void;
  onAnnuler: () => void;
}) {
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState('');

  async function envoyer(evenement: FormEvent<HTMLFormElement>) {
    evenement.preventDefault();
    const champs = new FormData(evenement.currentTarget);
    // La saisie n'a pas de fuseau : le navigateur l'interprète à l'heure de
    // l'appareil, puis toISOString() l'envoie en UTC.
    const enUtc = (nom: string) =>
      new Date(String(champs.get(nom))).toISOString();
    setEnvoi(true);
    setErreur('');
    try {
      await appel('/reservations', {
        methode: 'POST',
        jeton,
        corps: {
          equipement_id: equipement.id,
          debut: enUtc('debut'),
          fin: enUtc('fin'),
        },
      });
      onEnvoyee();
    } catch (e) {
      setErreur(messageErreur(e));
      setEnvoi(false);
    }
  }

  return (
    <form onSubmit={envoyer} aria-label={`Réserver : ${equipement.nom}`}>
      <label>
        Début
        <input name="debut" type="datetime-local" required autoFocus />
      </label>
      <label>
        Fin (30 jours au plus)
        <input name="fin" type="datetime-local" required />
      </label>
      {erreur && <p role="alert">{erreur}</p>}
      <div className="actions">
        <button type="submit" disabled={envoi}>
          {envoi ? 'Envoi…' : 'Envoyer la demande'}
        </button>
        <button type="button" className="secondaire" onClick={onAnnuler}>
          Fermer
        </button>
      </div>
    </form>
  );
}
