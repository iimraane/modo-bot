# Modo Bot (Omni Bot)

Modo Bot (or Omni Bot) is a Discord moderation bot focusing on a simple yet effective idea: monitoring messages, flagging sensitive content, and letting the staff manage the bot's behavior directly from an integrated dashboard.

The goal is to provide practical utility:
- Detect risky or inappropriate messages (text and images).
- Centralize alerts in a dedicated channel.
- Let the staff correct the bot directly from the alert messages.
- Learn progressively from staff reporting to adjust auto-moderation thresholds.
- Adapt to server-specific rules utilizing AI (OpenAI integrations).

## 🚀 Getting Started

Follow these steps to host your own instance of the Modo Bot.

### Prerequisites

- [Python 3.10+](https://www.python.org/)
- A Discord Bot Token (Create an application in the [Discord Developer Portal](https://discord.com/developers/applications))
- An OpenAI API Key (For the AI Rule Engine and evaluation)

### 1. Clone the repository

```bash
git clone https://github.com/your-username/modo-bot.git
cd modo-bot
```

### 2. Set up the Environment

Create a virtual environment and install the dependencies.

```bash
python -m venv .venv

# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

### 3. Configuration & Secrets

All sensitive information is excluded via `.gitignore`. You need to set them up manually.

1. **Environment Variables:**
   Copy the example environment file:
   ```bash
   cp .env.example .env
   ```
   Fill in your `.env` file with:
   - `DISCORD_TOKEN`: Your bot token from the Discord Developer Portal.
   - `OPENAI_API_KEY`: A valid OpenAI key.
   - `ERROR_WEBHOOK_URL`: A Discord webhook URL to receive critical system errors.

2. **Settings Database:**
   The bot uses a JSON file to store server-specific configurations (`settings.json`).
   Copy the example to initialize it:
   ```bash
   cp settings.example.json settings.json
   ```

### 4. Start the Bot

Run the bot directly using Python:

```bash
python main.py
```

## 🛠 Features & The Admin Dashboard

The bot is primarily controlled within Discord via a unified command:

```text
!admin
```

This dashboard serves as the central console for the bot where you can manage:
- **Coverage Mode**: Choose which channel receives alerts.
- **Access Rules**: Decide which roles/users can open the dashboard, report an error, or apply sanctions.
- **AI Thresholds**: Modify global strictness, tweak specific categories (e.g., Harassment, Hate, Spam), synchronize from external server rules, and auto-adjust based on reports.
- **Sanctions**: Adjust quick-actions (Mute, Kick, Ban) suggested when an alert is triggered.

## 📝 Demo Flow

1. **Open the Dashboard**: Type `!admin` in any channel.
2. **Setup Alert Channel**: Navigate to **Couverture (Coverage)** and click `Alertes ici` in your desired private moderation channel.
3. **Configure Permissions**: Under **Acces (Access)**, designate who can manage the bot, report errors, and enforce sanctions.
4. **Trigger Actions**: When a problematic message is sent, the bot posts an alert with context to the mapped channel. 
5. **Correct Mistakes**: Click `Signaler une erreur` on the alert if the bot misclassified a message. The bot will learn and auto-adjust its category thresholds given enough feedback.

## 🧪 Rule Lab

The **Rule Lab** allows the bot to ingest your specific server rules. By dedicating a channel to server rules, the bot uses `gpt-4o-mini` to summarize and extract the intent, adjusting its detection thresholds automatically to enforce them accurately.

## 🔒 Security

Do NOT upload or commit your `.env` or `settings.json`. The `.gitignore` is already configured to prevent credential leakages. Always ensure your bot's token and API keys are kept private.
# modo-bot
