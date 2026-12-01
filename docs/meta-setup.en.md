# Meta setup (the part only you can do)

These steps need your own Instagram, Facebook or Meta for Developers login. Everything else (server, code, tests) is ready in the package.

Meta renames menus now and then. If a button has another name, look for what it does.

## Quick list

| # | What | Where | Time |
|---|---|---|---|
| 1 | Switch Instagram to a **professional** account (Business or Creator) | Instagram app | 2 min |
| 2 | **Link** Instagram to a **Facebook Page** | Instagram app or Meta Business Suite | 3 min |
| 3 | Have a **business portfolio** (Business Manager) holding the Page and the Instagram account | business.facebook.com | 5 min |
| 4 | Create an **app** in Meta for Developers, linked to that portfolio | developers.facebook.com | 5 min |
| 5 | Give the app `instagram_basic` and `instagram_content_publish` (plus `pages_show_list`, `pages_read_engagement`) | App dashboard | 3 min |
| 6 | Create a **system user** and generate the **never-expiring token** | Business settings | 5 min |
| 7 | Paste the token on the server with `igpost token set` (nothing shows on screen) | Terminal | 1 min |

Then `igpost find-account --save` finds the account id by itself and `igpost doctor` checks everything.

---

## Path A (recommended): system-user token, never expires

### 1. Professional account
Instagram app: **Profile → ☰ → Settings and privacy → Account type and tools → Switch to professional account**. Pick *Business* or *Creator*. Personal accounts cannot publish through the API.

### 2. Linked Facebook Page
Instagram app: **Edit profile → Page → Connect or create**. A new, empty Page is fine. You can also link it in Meta Business Suite under **Settings → Accounts → Instagram accounts**.

### 3. Business portfolio
At **business.facebook.com**, create a portfolio if you have none. In **Settings → Accounts**, add the **Page** and the **Instagram account**.

### 4. App in Meta for Developers
1. Sign in at **developers.facebook.com** and accept the developer terms if asked.
2. **My Apps → Create App**. Pick the use case for managing Instagram content, or "Other" → type **Business**.
3. Link the app to your **business portfolio**.
4. In the app dashboard, add the **Instagram** product and choose the API setup **with Facebook login**.

### 5. Permissions
- `instagram_basic`
- `instagram_content_publish`
- `pages_show_list` and `pages_read_engagement` (to find the account linked to the Page)
- `business_management` (if asked when generating the token)

Publishing to **your own account** works with the app in **Development** mode, because you have a role in the app and the business. Publishing to **other people's accounts** needs Meta's **App Review** and **Advanced Access**.

### 6. System user and token
1. **business.facebook.com → Settings → Users → System users → Add**. Name it (e.g. `publisher`), role **Admin**.
2. **Assign assets**: the **app** (full control), the **Page** and the **Instagram account** (full control / manage content).
3. **Generate new token**: pick the app, expiration **Never**, tick the permissions from step 5.
4. Copy the token (starts with `EAA`). It is shown once. Don't send it over chat or e-mail.

### 7. Token on the server
```
igpost token set
```
Paste and press Enter. Nothing shows; the file is saved with mode 600, readable only by the service.

---

## Path B: 60-day token, no Facebook Page

The token (starts with `IGAA`) lasts 60 days and `igpost` refreshes it (weekly timer, and before publishing when it is older than 20 days). If the server stays off for more than 60 days, generate a new one.

1. **Professional** account (step 1 above).
2. App in Meta for Developers (step 4), adding the **Instagram** product with the API setup **with Instagram login**.
3. Permissions: `instagram_business_basic` and `instagram_business_content_publish`.
4. Under **Generate access tokens**, click **Add account**, sign in with Instagram and generate the token.
5. On the server: `igpost token set` and paste.

---

## Never
- Put the token in code, in `config.json`, in a spreadsheet or in a message.
- Turn off Facebook two-factor authentication "to make it easier".

## Errors
| Message | Likely cause |
|---|---|
| `find-account` finds nothing | Instagram not linked to the Page, or the system user did not get the Page/Instagram as assets |
| `(#10) Application does not have permission` | Token lacks `instagram_content_publish` |
| `Invalid OAuth access token` (code 190) | Token pasted wrong, revoked, or the 60-day one expired |
| `Media download has failed` (9004) | Instagram could not download the file: check `public_url` with `igpost doctor` (must be public HTTPS) |
| `limit reached` | More than 100 posts in 24 h; the item waits in the queue and goes out later |
