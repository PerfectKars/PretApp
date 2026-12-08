import { useCallback, useEffect, useState } from 'react';
import { messageErreur } from './api';

// Lecture avec ses trois états : chargement, erreur, données.
// `charger` doit être stable (useCallback), sinon la lecture tourne en boucle.
export function useDonnees<T>(charger: () => Promise<T>) {
  const [etat, setEtat] = useState<{ donnees?: T; erreur?: string }>({});
  const [version, setVersion] = useState(0);

  useEffect(() => {
    // Une réponse qui arrive après le démontage ou un rechargement est ignorée.
    let perimee = false;
    charger().then(
      (donnees) => {
        if (!perimee) setEtat({ donnees });
      },
      (erreur: unknown) => {
        if (!perimee)
          setEtat((avant) => ({ ...avant, erreur: messageErreur(erreur) }));
      },
    );
    return () => {
      perimee = true;
    };
  }, [charger, version]);

  const recharger = useCallback(() => setVersion((v) => v + 1), []);
  return { ...etat, recharger };
}
