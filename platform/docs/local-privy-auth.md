# Local Privy sign-in

This flow uses only a loopback PostgreSQL database named `uplift_factory_dev`. Database startup stays off unless explicitly enabled.

```sh
cp .env.example .env
touch .env.local
printf '%s\n' 'source_env .env' 'source_env_if_exists .env.local' > .envrc
```

Put the real local values in the ignored `.env.local`:

```dotenv
export PRIVY_APP_ID='YOUR_PRIVY_APP_ID'
export PRIVY_VERIFICATION_KEY='-----BEGIN PUBLIC KEY-----
...
-----END PUBLIC KEY-----'
```

`PRIVY_VERIFICATION_KEY` is Privy's ES256 verification public key, not the Privy app secret. Paste
the PEM exactly as Privy shows it, with real line breaks; `\n` written out as two characters is not
a line break and the key will not load.

The browser walk (`make check-browser`) needs none of this. Its server makes its own Privy settings
and ignores these two, since the walk signs its person in on its own and never talks to Privy.

## Before the first sign in

Turn identity tokens on for this app in the Privy Dashboard, under the app's user-data settings.
Signing in sends two things Privy issues for the same session: proof of the session itself, and the
separately signed record of the accounts connected to it. The app checks both and accepts neither
alone, so with identity tokens switched off every sign-in attempt is refused.

Review the files, then load them and start the app:

```sh
direnv allow
mix ecto.create
mix uplift_factory.setup_local_auth
mix phx.server
```

Open `http://localhost:4000/app` and use **Sign in**. `localhost` is the address to use; there is no separate setup for any other spelling of it. Sign out from the account control to verify both the local session and Privy session are cleared.

The setup task refuses production mode, non-loopback database hosts, and database names that do not end in `_dev` or `_test`. It prepares the protected local `platform_human_users` fixture and applies the current schema only to that guarded local database. It is not a production setup path.

## Current dependency risk

`npm audit --omit=dev --audit-level=high` reports no high-severity findings. The app overrides transitive WebSocket 8.x copies to fixed release 8.21.0 while retaining Privy React 3.34.0. Ten moderate `uuid` findings remain beneath Privy's MetaMask/Wagmi dependency path. npm's forced suggestion downgrades Privy and is not an acceptable fix; do not run `npm audit fix --force`. Recheck when Privy publishes a compatible dependency update.
