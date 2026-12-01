# Nifty Options Semi-Auto Bot (Groww)

Signal आने पर Telegram पर alert आता है, जिसमें **✅ Trade लो / ❌ Skip** के बटन होते हैं। आपके ✅ दबाने पर ही order लगता है। Exit (SL, target, trailing और 3:15 का square-off) bot खुद करता है और आपको बताता है।

## Strategy (सिर्फ option BUYING, इसलिए risk सीमित रहता है)
| चीज़ | नियम |
|---|---|
| Chart | Nifty spot, 5-min candle |
| CALL | 9 EMA, 21 EMA को नीचे से ऊपर cross करे, close दोनों EMA के ऊपर हो, RSI > 55 |
| PUT | 9 EMA, 21 EMA को ऊपर से नीचे cross करे, close दोनों EMA के नीचे हो, RSI < 45 |
| Strike | ATM, nearest weekly expiry (expiry के दिन अगले हफ्ते का contract) |
| SL / Target | premium का −25% / +50% (1:2) |
| Trailing | premium +25% होने पर SL को entry price पर ले आता है |
| Time | 9:30–2:30 बजे तक entry (expiry के दिन 1:00 बजे तक), 3:15 पर square-off |
| Limits | दिन में max 2 trade, max loss ₹3000, premium ₹400 से ज़्यादा हो तो skip |

ये सारी settings `config.py` में बदल सकते हैं।

## Setup (एक बार)
1. **Python 3.10+** install करें, फिर: `pip install -r requirements.txt`
2. **Keys की file बनाएं:** `.env.example` को copy करके `.env` नाम से save करें, फिर उसी में अपनी keys भरें।
   Windows में: `copy .env.example .env`
   ⚠️ **`.env` किसी को न भेजें और git में commit न करें** (`.gitignore` में पहले से है)। सारी settings (strategy, risk, timing) `config.py` में हैं — सिर्फ keys `.env` में जाती हैं।
3. **Groww API:** Groww पर F&O चालू होना चाहिए। Trading API का subscription लें, फिर Groww Cloud → API Keys से **TOTP token + secret** बनाएं और `.env` में `GROWW_API_KEY` / `GROWW_TOTP_SECRET` में भरें।
   SEBI के नए algo rules (1 अप्रैल 2026 से) के तहत Groww static IP या कोई और registration माँग सकता है। उनकी API settings में जो लिखा हो, वही करें।
4. **Telegram:**
   - @BotFather → `/newbot` → token को `.env` के `TELEGRAM_BOT_TOKEN` में डालें
   - अपने bot को "hi" भेजें, फिर browser में खोलें: `https://api.telegram.org/bot<TOKEN>/getUpdates` → वहाँ से `"chat":{"id":...}` वाला नंबर `.env` के `TELEGRAM_CHAT_ID` में डालें
5. **Backtest:** `python backtest.py`. यह पिछले ~3 महीने का अंदाज़ा देता है। इसमें theta, slippage और IV का असर शामिल नहीं है।
6. **Paper trading:** `.env` में `PAPER_MODE=true` रखकर रोज़ `python bot.py` चलाएं (9:10 तक)। इसमें data असली होता है, पर order नकली। **कम से कम 2–3 हफ्ते** ऐसे ही चलाएं।
7. Paper में नतीजे ठीक लगें, तब ही `.env` में `PAPER_MODE=false` करें और 1 lot से शुरू करें।

## PC बंद न हो
Bot पूरे market time चलना चाहिए। Laptop sleep में न जाए, या फिर कोई सस्ता cloud VPS ले लें (static IP वाला, SEBI rule के लिए वही ठीक रहेगा)।

## Web Dashboard (optional)
एक password वाला web panel है (`dashboard.py`) जिससे bot को monitor + start/stop कर सकते हैं।

**चलाना:** `.env` में `DASHBOARD_PASSWORD` (strong) और `DASHBOARD_SECRET` (कोई लंबा random string) भरें, फिर `python dashboard.py` → browser में `http://<ip>:8080` खोलें। Server पर systemd से चलाने की पूरी steps `deploy/DEPLOY.md` में हैं।

**दिखता क्या है:** RUNNING/STOPPED, PAPER/LIVE, आज का P&L, trades, loss-budget, Groww clear cash, खुली position (entry/SL/target/LTP/unrealized P&L), last signal, recent trades। Page हर 3 sec में खुद refresh होता है।

**Start/Stop:** ▶ Start / ■ Stop buttons bot को `systemctl` से चलाते/रोकते हैं। Stop करने पर खुली position पहले square-off होती है, फिर bot बंद होता है।

**⚙ Settings (keys update):** Groww और Telegram keys यहीं से बदल सकते हैं।
- **सिर्फ़ उसी key का `Change` box tick करें जिसे बदलना है** — बाक़ी keys को हाथ नहीं लगता। (यह browser autofill से गलती से दूसरी keys overwrite होने से बचाता है।)
- मौजूदा value कभी दिखती नहीं (safety); save करने के लिए dashboard password फिर से डालना पड़ता है।
- बदलने के बाद **Test Telegram** / **Test Groww login** से check करें, और bot को **Stop → Start** करें ताकि नई keys लग जाएं।

**⚠️ Security:**
- Public URL पर password plain HTTP में जाता है — इसे **HTTPS reverse proxy (Caddy/nginx)** के पीछे रखें (`deploy/DEPLOY.md` में Caddy की steps हैं)।
- Browser को इस site के लिए password/autofill save करने से मना कर दें (address bar के key icon से), ताकि admin form में अपने‑आप कुछ न भरे।

## ज़रूरी सावधानियाँ
- पहली बार live चलाते समय Groww app खुला रखें और देखते रहें कि order सही लगे, SL लगा या नहीं।
- अगर Telegram पर "🚨 EXIT FILL NAHI HUA" आए, तो Groww app से position **खुद तुरंत** बंद करें।
- Groww SDK के कुछ response field (जैसे order status, average price) docs में पूरे नहीं लिखे हैं। पहले हफ्ते में console पर `[ORDER]` वाली lines ज़रूर देखें।
- यह कोई guaranteed profit system नहीं है। SEBI की study के अनुसार F&O में ज़्यादातर retail traders पैसा गंवाते हैं। उतना ही पैसा लगाएं जितना खोने की हिम्मत हो।
