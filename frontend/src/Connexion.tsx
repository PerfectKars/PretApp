import { useState, type FormEvent } from 'react';
import { appel, messageErreur } from './api';

export function Connexion({ onJeton }: { onJeton: (jeton: string) => void }) {
  const [inscription, setInscription] = useState(false);
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState('');

  async function envoyer(evenement: FormEvent<HTMLFormElement>) {
    evenement.preventDefault();
    const champs = Object.fromEntries(new FormData(evenement.currentTarget));
    setEnvoi(true);
    setErreur('');
    try {
      if (inscription) {
        await appel('/comptes', { methode: 'POST', corps: champs });
      }
      const { email, mot_de_passe } = champs;
      const { access_token } = await appel<{ access_token: string }>(
        '/connexion',
        { methode: 'POST', corps: { email, mot_de_passe } },
      );
      onJeton(access_token);
    } catch (e) {
      setErreur(messageErreur(e));
      setEnvoi(false);
    }
  }

  return (
    <section aria-labelledby="titre-connexion">
      <h2 id="titre-connexion">
        {inscription ? 'Créer un compte' : 'Se connecter'}
      </h2>
      <form onSubmit={envoyer}>
        {inscription && (
          <>
            <label>
              Prénom
              <input
                name="prenom"
                autoComplete="given-name"
                maxLength={100}
                required
              />
            </label>
            <label>
              Nom
              <input
                name="nom"
                autoComplete="family-name"
                maxLength={100}
                required
              />
            </label>
          </>
        )}
        <label>
          Adresse e-mail
          <input name="email" type="email" autoComplete="email" required />
        </label>
        <label>
          Mot de passe{inscription && ' (12 caractères au moins)'}
          <input
            name="mot_de_passe"
            type="password"
            autoComplete={inscription ? 'new-password' : 'current-password'}
            minLength={inscription ? 12 : undefined}
            maxLength={128}
            required
          />
        </label>
        {erreur && <p role="alert">{erreur}</p>}
        <button type="submit" disabled={envoi}>
          {envoi ? 'Envoi…' : inscription ? 'Créer le compte' : 'Se connecter'}
        </button>
      </form>
      <button
        type="button"
        className="lien"
        onClick={() => {
          setInscription(!inscription);
          setErreur('');
        }}
      >
        {inscription ? "J'ai déjà un compte" : 'Créer un compte emprunteur'}
      </button>
    </section>
  );
}
