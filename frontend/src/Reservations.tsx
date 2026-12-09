import { useCallback, useState } from 'react';
import { appel, messageErreur, type Reservation, type Statut } from './api';
import { useDonnees } from './useDonnees';

const LIBELLES: Record<Statut, string> = {
  pending: 'En attente',
  approved: 'Validée',
  rejected: 'Refusée',
  cancelled: 'Annulée',
  collected: 'Retirée',
  returned: 'Rendue',
};

const ACTIONS = {
  approve: 'Valider',
  reject: 'Refuser',
  cancel: 'Annuler',
  collect: 'Enregistrer le retrait',
  return: 'Enregistrer le retour',
} as const;
type Action = keyof typeof ACTIONS;

// Stockées en UTC, affichées à l'heure de Paris.
const format = new Intl.DateTimeFormat('fr-FR', {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'Europe/Paris',
});

// Ne propose que les transitions permises ; le serveur les revérifie.
function actionsPossibles(statut: Statut, responsable: boolean): Action[] {
  if (statut === 'pending') {
    return responsable ? ['approve', 'reject', 'cancel'] : ['cancel'];
  }
  if (statut === 'approved') {
    return responsable ? ['collect', 'cancel'] : ['cancel'];
  }
  // Après la remise, seul le retour clôt le prêt ; l'annulation n'existe plus.
  return statut === 'collected' && responsable ? ['return'] : [];
}

type Props = { jeton: string; responsable: boolean };

export function Reservations({ jeton, responsable }: Props) {
  const charger = useCallback(
    () => appel<Reservation[]>('/reservations', { jeton }),
    [jeton],
  );
  const { donnees, erreur, recharger } = useDonnees(charger);
  const [envoi, setEnvoi] = useState(false);
  const [refus, setRefus] = useState('');

  async function decider(reservation: Reservation, action: Action) {
    setEnvoi(true);
    setRefus('');
    try {
      await appel(`/reservations/${reservation.id}/${action}`, {
        methode: 'POST',
        jeton,
      });
    } catch (e) {
      setRefus(`${reservation.equipement_nom} : ${messageErreur(e)}`);
    }
    // Aussi après un refus : la liste affichée était peut-être périmée.
    recharger();
    setEnvoi(false);
  }

  return (
    <section aria-labelledby="titre-reservations">
      <h2 id="titre-reservations">
        {responsable ? 'Toutes les réservations' : 'Mes réservations'}
      </h2>
      <button type="button" className="secondaire" onClick={recharger}>
        Actualiser
      </button>
      {refus && (
        <p role="alert" className="confirmation">
          {refus}
        </p>
      )}
      {erreur && <p role="alert">{erreur}</p>}
      {!donnees && !erreur && <p>Chargement des réservations…</p>}
      {donnees?.length === 0 && <p>Aucune réservation pour le moment.</p>}
      <ul className="cartes">
        {donnees?.map((reservation) => (
          <li key={reservation.id}>
            <h3>{reservation.equipement_nom}</h3>
            <p>
              Du {format.format(new Date(reservation.debut))} au{' '}
              {format.format(new Date(reservation.fin))}
              {responsable && ` · ${reservation.emprunteur_nom}`}
              {' · '}
              <strong>{LIBELLES[reservation.statut]}</strong>
              {reservation.en_retard && (
                <strong className="retard"> · En retard</strong>
              )}
            </p>
            {reservation.retire_le && (
              <p>
                Retirée le {format.format(new Date(reservation.retire_le))}
                {reservation.rendu_le &&
                  `, rendue le ${format.format(new Date(reservation.rendu_le))}`}
              </p>
            )}
            <div className="actions">
              {actionsPossibles(reservation.statut, responsable).map(
                (action) => (
                  <button
                    key={action}
                    type="button"
                    className={
                      action === 'approve' || action === 'collect'
                        ? undefined
                        : 'secondaire'
                    }
                    disabled={envoi}
                    // Distingue les boutons identiques pour un lecteur d'écran.
                    aria-label={`${ACTIONS[action]} : ${reservation.equipement_nom}, ${reservation.emprunteur_nom}, ${format.format(new Date(reservation.debut))}`}
                    onClick={() => decider(reservation, action)}
                  >
                    {ACTIONS[action]}
                  </button>
                ),
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
