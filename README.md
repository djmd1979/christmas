# Don's Christmas Giving 🎄

A small, very festive website where each invited person picks one charity, and
Don donates to it on their behalf (the amount is DONATION_AMOUNT in `.env`). Nobody pays anything on the site.

- Everyone gets a **personal link** and picks **one** charity (they can change
  their mind until choices close).
- The main page shows **how many people picked each charity**, never who.
- The **admin page** (`/admin`) shows who picked what and how much each
  charity gets, with a spreadsheet download.

Built with Flask, gunicorn and python-dotenv, like Don's other sites.

## What's in here

| File | What it is |
|---|---|
| `app.py` | The website |
| `templates/`, `static/` | Page layouts, Christmas styling, snow and confetti |
| `charities.json` | The list of charities shown (edit to change it) |
| `.env.example` | Example settings; copy to `.env` |
| `christmas.service` | Example systemd service to keep it running |
| `data/` | Created when it runs; everyone's choices are saved here |

## Setting it up on Zuluserver

1. **Get the code**

   ```
   git clone https://github.com/djmd1979/christmas.git
   cd christmas
   ```

2. **Install** (same as your other Flask sites)

   ```
   python3 -m venv venv
   venv/bin/pip install -r requirements.txt
   ```

3. **Settings**

   ```
   cp .env.example .env
   ```

   Then edit `.env`:
   - `ADMIN_PASSWORD`: your own admin password. The admin page stays locked
     until you change it from `change-me-please`.
   - `SECRET_KEY`: paste in a random string from
     `python3 -c "import secrets; print(secrets.token_hex(32))"`
   - `GIFT_AID`: `yes` to say on the site and cards that Gift Aid is added
     (the charity gets 25% more, e.g. £15 becomes £18.75), `no` to leave it out.
   - `DEADLINE`: the last day people can choose (e.g. `2026-12-31`). Choices
     close by themselves after that day. Leave it empty for no deadline.
   - `BASE_URL`: the site's web address, e.g. `https://christmas.donaldj.co.uk`.
     Everyone's personal links are built from this.

4. **Try it**

   ```
   venv/bin/gunicorn -w 2 -b 127.0.0.1:8080 app:app
   ```

   Visit `http://localhost:8080` on the server (or use `curl`). If port 8080
   is used by another site, pick another port, here and in the next steps.

5. **Keep it running.** Run it the same way as your other sites. If you use
   systemd, `christmas.service` is a ready-made example: fix the user name
   and paths, then:

   ```
   sudo cp christmas.service /etc/systemd/system/
   sudo systemctl enable --now christmas
   ```

6. **Add the subdomain to your Cloudflare tunnel**, pointing
   `christmas.donaldj.co.uk` at `http://localhost:8080`, the same way your
   other sites are set up (a Public Hostname in the Zero Trust dashboard, or an
   `ingress` entry in cloudflared's `config.yml`).

## Using it

1. Go to `https://christmas.donaldj.co.uk/admin` and sign in.
2. Under **Add people**, type everyone's names, one per line, and press Add.
3. Press **Copy link** next to each person and send it to them. Anyone with a
   link can choose for that person, so send each link only to its owner.
4. To post or hand out cards instead, press **Print cards for everyone** (or
   **Print card** next to one person). This gives A4 sheets with four A6 cards
   each, every one with that person's own QR code. Print at 100% / actual size,
   no margins, with background graphics on, then cut along the dashed lines.
5. When everyone has chosen, press **Close choices**.
6. Use **Who to donate to** (or **Download as spreadsheet**) to make the
   donations.

## Telegram notifications (optional)

Get a Telegram message like "🎄 Calum chose MND Scotland" whenever someone
makes or changes their choice.

1. In Telegram, open a chat with **@BotFather**, send `/newbot`, and follow
   the steps (any name will do). It gives you a token that looks like
   `123456789:ABCdef...`.
2. Open your new bot (BotFather gives you a link) and send it any message,
   e.g. "hello". This lets the bot message you back.
3. Put the token in `.env` as `TELEGRAM_BOT_TOKEN=...` and restart the site.
4. On the admin page, under **Telegram notifications**, press
   **Send a test message**. The site finds your chat and sends you a test.

Keep the token private. If anything goes wrong with Telegram, people can
still make their choices as normal.

## Changing the charities

Edit `charities.json`, keeping the same layout, then restart the site.
Don't change a charity's `id` once people have picked it.

## Updating later

```
git pull
venv/bin/pip install -r requirements.txt
sudo systemctl restart christmas
```

Back up `data/picks.db` if you want to keep a copy of the choices.
