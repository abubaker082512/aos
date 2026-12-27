# Twilio Voice trial setup

AgentOS can use a Twilio trial account for small, verified-number call tests. Twilio trial restrictions apply; this integration is intended for development only.

## Configure the server

1. Create a Twilio account and enable Programmable Voice.
2. Verify the phone numbers you will call. Trial outbound calls only reach verified recipients and are country restricted.
3. Expose the local app to Twilio with a public HTTPS tunnel, such as ngrok forwarding to `http://127.0.0.1:8000`.
4. Add these values to the server's `.env` file. Keep the Auth Token secret and do not commit `.env`.

```dotenv
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_PUBLIC_BASE_URL=https://your-public-tunnel.example
TWILIO_FROM_NUMBER=+17372508034
TWILIO_TRIAL_MODE=true
```

Set `TWILIO_FROM_NUMBER` to a Twilio voice-enabled number owned by the account identified by `TWILIO_ACCOUNT_SID`. Trial outbound calls use this number as `From` and the AgentOS public webhook as `Url`. Add the verified recipient as an authorized outbound call in AgentOS, then click **Call**. When the recipient answers, AgentOS identifies itself as an AI real estate assistant and asks for consent to audio recording and transcript storage. After the recipient presses 1, the call is recorded through Twilio and the workspace Brain conversation begins in US English. If Twilio cannot start recording, the call ends without beginning the Brain conversation. Trial verification and country restrictions still apply.

Keep `TWILIO_AUTH_TOKEN` secret and do not commit `.env`. If a call is rejected with a caller ID or phone-number ownership error, confirm that the sender number and Account SID belong to the same Twilio account.

Restart the app. The Inbound and Outbound Calls pages should show **Twilio Programmable Voice connected · Trial mode**. The UI shows the tenant-specific inbound webhook and status callback URLs. In the Twilio Console, set the voice-enabled number's **A call comes in** webhook to the inbound URL using HTTP POST. If the Console provides **Call status changes**, set it to the displayed status URL using HTTP POST too.

## Test calls

- **Inbound:** Call the Twilio number and say “hello.” AgentOS listens for the caller's opening, welcomes them by business name, then gives a separate recording and transcription notice; no keypad input is required. Callers who do not agree can hang up during the notice. If they stay on the line, Twilio recording starts, one beep plays, and the Brain conversation begins. The saved recording starts after the notice and tone, so the caller's opening is not stored. The caller's later English speech is sent to the configured AgentOS Brain, and its replies are spoken back.
- **Outbound:** Create an authorized outbound call using an E.164 phone number. Click **Call** in the queue. Once the recipient consents, the AgentOS Brain handles the real estate conversation and call status is synchronized back into AgentOS. The recipient must be verified on a trial account.
- **Review:** Consented calls appear under **Recordings & Transcripts**. The recording reference is stored with the call in AgentOS; authorized users can play audio through the app, which retrieves it from Twilio. Speech transcripts are stored in the tenant database.

The app validates Twilio's `X-Twilio-Signature` on every public webhook. If the public tunnel URL changes, update `TWILIO_PUBLIC_BASE_URL` and restart the app, then update the Twilio number's Voice URL.

## Trial limitations

Twilio's trial permits only verified numbers and is country restricted. Current trial limits include 10 minutes per call, 75 total Voice minutes, and five concurrent calls. Trial calls use the AgentOS webhook and Brain, while Twilio's account restrictions remain in effect. Set `TWILIO_TRIAL_MODE=false` only after the account is upgraded and configured for production calling.
