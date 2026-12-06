# User guide: connect Claude to the logistics server

This guide is for people who use the server through Claude. If you run the server, see the
[README](../README.md).

## What you need

Your administrator gives you three things, over a private channel:

1. **The server address**, ending in `/mcp`.
2. **Your email address**, the one the administrator registered for you.
3. **Your access code**. It is personal: do not share it or post it in a chat.

You also need a Claude account. On a Team or Enterprise plan, an owner of your organization must
first add the server as a connector (see "Team and Enterprise plans" below).

## Connect (once)

1. In Claude (claude.ai or the desktop app), open **Customize > Connectors**.
2. Click **Add**, then **Add custom connector**.
3. Paste the server address and click **Continue**.
4. If Claude asks for the sign-in method, choose **OAuth**. If it asks how Claude should register
   itself, choose automatic registration.
5. Click **Add**, then **Connect** on the new connector.
6. A sign-in page opens in your browser. Check that it shows the app name and the address you will be
   sent back to, then enter your **email** and **access code** and click **Continue**.
7. The browser returns to Claude. The connector now shows as connected.

You do not copy or paste any token. Claude gets its own.

## Use it

Open a chat, click **+**, then **Connectors**, and make sure the connector is on. Then ask in plain
words. Some examples:

- "Show me my trips." or "Which of my trips are in transit?"
- "What is the status of trip 20418?" or "Send me the documents for trip 20402."
- "How much would it cost to move a dry load from one city to another?" (name the cities and the
  type of equipment, for example dry or refrigerated)
- "Request a refrigerated trip of grapes from one city to another, loading on 2026-12-10."
  Claude will ask for anything missing. The request is registered right away, with its folio and
  price, and the team then assigns a carrier. Asking twice for the same trip does not create two.

Claude shows the answer from the server. Prices come only from the server: if it says there is no
automatic price for a route, ask your contact to quote it. You see your own company's trips only.

To check that the connection works, type: "Use the hello tool to greet me."

## Staying signed in

Claude renews its access by itself, so you normally sign in only once. If your session ends (for
example after several weeks, or because the administrator reset your code), the connector shows as
disconnected. Click **Connect** on it and sign in again.

## If something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| "Wrong email or code." | The email or code is not right. The page does not say which. | Check for typos and extra spaces. Ask the administrator to confirm your email and code. |
| "Too many attempts. Try again later." | Several wrong tries were made for that email. | Wait 15 minutes, then try once with the correct code. A correct code during the wait is still refused. |
| "This sign-in link has expired." | You took too long (about 10 minutes) or opened an old tab. | Go back to Claude and click **Connect** again. |
| The connector says it cannot connect | The server is off or its address is wrong. | Check the address with the administrator. |
| It worked before and now asks you to sign in | Your session ended. | Click **Connect** and sign in again. |
| You sign in but get no access | The administrator disabled your account. | Contact the administrator. |

The waiting times above are the usual ones. Your administrator can change them.

## Keep it safe

- Your access code is like a password. Never send it by chat or email in the clear, and never give it
  to anyone else, including people who say they are from support.
- Only sign in on a page whose address is your server's. Sign in only when the page names the app
  and a return address you recognise.
- If you think someone has seen your code, tell the administrator at once. They can replace it and
  end every open session.
- When you stop needing access, ask the administrator to disable your account.

## Team and Enterprise plans

An owner of your organization adds the connector once, under **Organization settings > Connectors**
(**Add > Custom > Web**, then the server address). After that, each member opens
**Customize > Connectors**, clicks **Connect** on it, and signs in with their own email and code.
