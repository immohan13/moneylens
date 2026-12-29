# Accounts and sign-in

Everyone who uses Money Lens on this computer has their own account and sees only their own portfolio. Sign in with an email and password, or with Google once you've set it up. The demo at `/demo` needs no account.

- **The first account** created on a computer is the owner's: it uses the `holdings.csv`, `transactions.csv` and other files already in the project folder.
- **Every other account** needs an invite, starts empty and keeps its files in `users/<id>/`, which is git-ignored.

## Invite someone

Only the owner can invite people, and nobody can create an account without an invite, by email or with Google.

1. Open **Your account** from the menu at the top right, and find **Invite family**.
2. Enter the person's name, choose **Create invite link** and copy the link. It's shown only once.
3. Send it to them privately: whoever opens it first can use it.

Each link makes one account and stops working after 7 days. You can cancel an unused one on the same card. People who already have an account keep it and don't need a link.

While Money Lens listens only on `127.0.0.1`, a link opens only on the same computer, and you need to sign out before someone else uses it there.

## Set up "Continue with Google"

The button appears once a Google client ID and secret are in `.env`. It's free and takes a few minutes. Use a personal Google account.

1. Open the [Google Cloud console](https://console.cloud.google.com/) and create a project, e.g. `Money Lens`.
2. Go to **APIs & Services > OAuth consent screen** and start the setup. App name: `Money Lens`; audience: **External**; use your own email for support and contact.
3. Under **Audience**, add the Google addresses that may sign in as test users. While the app is in testing, only those people can use the button.
4. Go to **Credentials > Create credentials > OAuth client ID** and choose **Web application**.
5. Under **Authorized redirect URIs**, add the address you open Money Lens at, exactly:

   ```text
   http://127.0.0.1:4321/callback/google
   http://127.0.0.1:3000/callback/google
   ```

6. Copy the client ID and secret into `.env` yourself, then restart the server:

   ```text
   GOOGLE_CLIENT_ID=...
   GOOGLE_CLIENT_SECRET=...
   ```

Money Lens asks Google only for your name, email and account id. If you already have a password account with the same email, sign in with the password first, then choose **Connect Google** on your account page.

## Forgotten password

No email is sent from this computer, so reset it in a terminal:

```powershell
.\.venv\Scripts\python -m pipeline.accounts list
.\.venv\Scripts\python -m pipeline.accounts reset-password you@example.com
```

## What this protects, and what it doesn't

- The server checks the session before returning any data. Passwords are stored as salted scrypt hashes and sessions as SHA-256 hashes; five wrong passwords lock an email for up to 15 minutes; sessions last 30 days.
- The files themselves aren't encrypted. Anyone who can use your Windows account can open them, so sign-in protects the app, not the computer.
- The server listens only on `127.0.0.1`. Before putting it on the internet it would also need HTTPS, email verification, password reset by email, account deletion and a privacy policy.
