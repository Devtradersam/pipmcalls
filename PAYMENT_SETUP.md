# Flutterwave and email setup

Add the values from `.env.example` to your local `.env`; never place them in frontend JavaScript or commit them.

1. In Flutterwave, create a webhook with URL `https://YOUR-DOMAIN/api/payments/flutterwave/webhook` and set the same secret hash as `FLUTTERWAVE_WEBHOOK_HASH`.
2. Add your Flutterwave secret key as `FLUTTERWAVE_SECRET_KEY`. The server creates the payment, verifies each successful transaction directly with Flutterwave, then creates the access code.
3. In Resend, verify a sending domain and set `RESEND_API_KEY` plus `EMAIL_FROM`. The payment confirmation email contains the access code, and email addresses are not stored in the local database.
4. Set `FLUTTERWAVE_CURRENCY` to a currency enabled on your Flutterwave account. The listed plan prices are currently USD; change the plan amounts in `app.py` if you sell in NGN.

For production, run behind HTTPS and replace the current local SQLite database with PostgreSQL before accepting real payments. Configure a secure persistent session store, CSRF middleware, and managed backups as part of deployment.
