import { useCallback, useEffect, useState } from 'react';
import { appel, surSessionRefusee, type Utilisateur } from './api';
import { Catalogue } from './Catalogue';
import { Connexion } from './Connexion';
import { Reservations } from './Reservations';
import { useDonnees } from './useDonnees';

// sessionStorage : le jeton survit à un rechargement, pas à la fermeture de
// l'onglet. Lisible par un script injecté (XSS), limite connue.
const CLE_JETON = 'pretapp.jeton';

export function App() {
  const [jeton, setJeton] = useState(
    () => sessionStorage.getItem(CLE_JETON) ?? undefined,
  );

  function connecter(nouveau: string) {
    sessionStorage.setItem(CLE_JETON, nouveau);
    setJeton(nouveau);
  }

  const oublier = useCallback(() => {
    sessionStorage.removeItem(CLE_JETON);
    setJeton(undefined);
  }, []);

  useEffect(() => surSessionRefusee(oublier), [oublier]);

  return (
    <main>
      <header>
        <h1>PretApp</h1>
        <p>Prêt de matériel — projet personnel, données fictives.</p>
      </header>
      {jeton ? (
        // La clé repart d'un état neuf quand on change de compte.
        <Espace key={jeton} jeton={jeton} onFin={oublier} />
      ) : (
        <>
          <Connexion onJeton={connecter} />
          <Catalogue />
        </>
      )}
    </main>
  );
}

function Espace({ jeton, onFin }: { jeton: string; onFin: () => void }) {
  const charger = useCallback(
    () => appel<Utilisateur>('/moi', { jeton }),
    [jeton],
  );
  const { donnees: moi, erreur, recharger } = useDonnees(charger);
  // Change à chaque demande envoyée : la liste est alors relue.
  const [demandes, setDemandes] = useState(0);

  async function deconnecter() {
    // Le jeton est oublié ici même si le serveur ne répond pas.
    await appel('/deconnexion', { methode: 'POST', jeton }).catch(() => {});
    onFin();
  }

  if (!moi) {
    return erreur ? (
      <p role="alert">
        {erreur}{' '}
        <button type="button" onClick={recharger}>
          Réessayer
        </button>
      </p>
    ) : (
      <p role="status">Chargement de votre compte…</p>
    );
  }

  // L'affichage suit le rôle pour le confort ; le serveur contrôle chaque action.
  return (
    <>
      <div className="compte">
        <p>
          {moi.prenom} {moi.nom} · {moi.role}
        </p>
        <button type="button" className="secondaire" onClick={deconnecter}>
          Se déconnecter
        </button>
      </div>
      <Reservations
        key={demandes}
        jeton={jeton}
        responsable={moi.role === 'responsable'}
      />
      <Catalogue
        jeton={moi.role === 'emprunteur' ? jeton : undefined}
        onDemande={() => setDemandes((n) => n + 1)}
      />
    </>
  );
}
