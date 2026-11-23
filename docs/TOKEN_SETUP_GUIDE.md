# Access Token Setup Guide (`docs/TOKEN_SETUP_GUIDE.md`)

> **Governed by Fix Gear Spec v2 §4.**  
> Comprehensive, beginner-friendly manual for obtaining free API access tokens for YouTube Shorts, TikTok, Instagram Reels, and X (Twitter), plus the zero-setup Assisted Manual Upload alternative.

---

## ⚡ Zero-Setup Alternative: Assisted Manual Upload (Recommended)

**You do NOT need API tokens or developer accounts to post clips!**

If you don't want to go through developer console setup:
1. Click the green **🚀 Assisted Upload (1-Click)** button on any clip card in the web UI.
2. AutoClipper automatically:
   - Highlights your rendered `.mp4` file directly in Windows File Explorer.
   - Copies your pre-formatted Title, Caption, Hashtags, and Pinned Comment directly to your system clipboard.
   - Opens the platform's Creator Studio upload page in your browser.
3. Simply drag & drop the clip and paste (`Ctrl+V`) your metadata. **100% free, 0 API setup, 0 quota limits.**

---

## 🔑 Official Developer API Token Guides

If you want direct 1-click in-app posting via official APIs, follow the platform-specific guides below. All credentials are saved **strictly on your machine in the OS Keychain (Windows Credential Manager)**; tokens are never sent to external servers or cloud relays.

---

### 1. YouTube Shorts (YouTube Data API v3)

YouTube provides 10,000 free API units daily (Google Cloud Console).

#### Step-by-Step Walkthrough:
1. Open the [Google Cloud Console](https://console.cloud.google.com/) and sign in with your Google account.
2. Click the project dropdown at the top and click **New Project** (name it `AutoClipper`).
3. In the left navigation, go to **APIs & Services > Library**:
   - Search for **YouTube Data API v3**.
   - Click it and click **Enable**.
4. Go to **APIs & Services > OAuth consent screen**:
   - Select User Type: **External** and click **Create**.
   - Enter an App name (`AutoClipper`) and your email address.
   - Under **Scopes**, click **Add or Remove Scopes**, filter for `youtube.upload`, and select:
     `https://www.googleapis.com/auth/youtube.upload`
   - Under **Test Users**, add your personal Google/YouTube account email. Click **Save and Continue**.
5. Go to **APIs & Services > Credentials**:
   - Click **Create Credentials > OAuth client ID**.
   - Application type: **Desktop App** or **Web Application**.
   - Note down your `Client ID` and `Client Secret`.
6. **Get your Access Token via OAuth 2.0 Playground (Fastest method):**
   - Open [Google OAuth 2.0 Playground](https://developers.google.com/oauthplayground).
   - Click the gear icon (⚙️) in the top right, check **Use your own OAuth credentials**, and enter your `OAuth Client ID` and `OAuth Client Secret`.
   - In Step 1 on the left, scroll to **YouTube Data API v3** and select `https://www.googleapis.com/auth/youtube.upload`.
   - Click **Authorize APIs** and log in with your YouTube channel account.
   - In Step 2, click **Exchange authorization code for tokens**.
   - Copy the resulting **Access token**.
7. In AutoClipper, click **🔗 Link Accounts** in the header, paste your token under **YouTube Shorts**, and click **Save to OS Keychain**.

---

### 2. TikTok (TikTok Content Posting API v2)

TikTok offers a free developer tier for direct video publishing.

#### Step-by-Step Walkthrough:
1. Go to the [TikTok for Developers Portal](https://developers.tiktok.com/) and log in with your TikTok account.
2. Click **Manage Apps > Add New App**.
3. Fill in your App Name (`AutoClipper`) and description.
4. Under **Products**, add the **Content Posting API**.
5. Under **Permissions**, request:
   - `video.upload`
   - `video.publish`
6. In your App settings, create an OAuth 2.0 User Access Token for your account.
7. Copy the Access Token.
8. In AutoClipper, click **🔗 Link Accounts**, paste under **TikTok**, and click **Save to OS Keychain**.

---

### 3. Instagram Reels (Meta Graph API)

Instagram Reels posting requires an Instagram Professional/Creator/Business account linked to a Facebook Page.

#### Step-by-Step Walkthrough:
1. Ensure your Instagram account is switched to **Professional** or **Creator** in the Instagram mobile app (Settings > Account > Switch to Professional Account).
2. Connect your Instagram account to a Facebook Page you manage.
3. Open [Meta for Developers](https://developers.facebook.com/) and log in with your Facebook account.
4. Click **My Apps > Create App**:
   - Choose app type **Business**.
   - Enter App Name (`AutoClipper`).
5. In your App Dashboard, find **Instagram Graph API** and click **Set Up**.
6. Open the [Meta Graph API Explorer](https://developers.facebook.com/tools/explorer/):
   - In the top right, select your App.
   - Under **User or Page**, select **Get User Access Token** (or Page Access Token).
   - Under **Permissions**, add:
     - `instagram_basic`
     - `instagram_business_content_publish`
     - `pages_show_list`
   - Click **Generate Access Token** and approve permissions.
7. Retrieve your **Instagram Business Account ID**:
   - In the Graph API Explorer URL bar, run:
     `GET me/accounts?fields=instagram_business_account`
   - Copy the numeric `id` inside `instagram_business_account`.
8. In AutoClipper, click **🔗 Link Accounts**:
   - Paste the Access Token in the **Instagram Access Token** field.
   - Paste the numeric Account ID in the **Instagram Account ID** field.
   - Click **Save to OS Keychain**.

---

### 4. X / Twitter (X API v2)

X offers a free Developer tier allowing media uploads and video tweets.

#### Step-by-Step Walkthrough:
1. Open the [X Developer Portal](https://developer.x.com/) and sign in with your X account.
2. Sign up for the **Free Developer Access** tier.
3. In the Developer Portal dashboard, click **Create Project & App**:
   - Name your project and app (`AutoClipper`).
4. In your App settings under **User authentication settings**, click **Set up**:
   - App permissions: **Read and Write**.
   - Type of App: **Web App, Automated App or Bot**.
   - Callback / Redirect URI: `http://127.0.0.1:8000` (or `https://localhost`).
   - Website URL: `http://127.0.0.1:8000`.
   - Click **Save**.
5. Go to the **Keys and Tokens** tab:
   - Under **Authentication Tokens**, generate your **Bearer Token** or **OAuth 2.0 User Access Token**.
   - Copy the token string.
6. In AutoClipper, click **🔗 Link Accounts**, paste under **X / Twitter**, and click **Save to OS Keychain**.

---

## 🔒 Security & Privacy Invariants

- **Zero Cloud Relay:** AutoClipper never proxies credentials through third-party servers. All requests go directly from your local machine (`127.0.0.1`) to the official platform endpoints.
- **Sovereign Keychain Storage:** On Windows, credentials are encrypted and stored in the **Windows Credential Manager** under the `AutoClipper` target name via the Python `keyring` library.
- **Tokens Never Sent to Browser:** The web UI only receives masked status indicators (e.g. `🟢 Connected (...1234)`). Raw tokens are never sent in API responses.
