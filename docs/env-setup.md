# Env Setup

This repo can auto-discover some deployment values, but a few must come from you because they depend on your Telegram account, your bot, or resources that do not exist yet.

## Already filled automatically

These values are already set in `./.env`:

- `AZURE_SUBSCRIPTION_ID=80d2563f-6de1-4cfa-9576-c3f85567e93d`
- `TELEGRAM_WEBHOOK_SECRET=<generated>`
- `ADMIN_RETRY_TOKEN=<generated>`
- `ADMIN_PUBLIC_KEY_PATH=C:\Users\rm140\.ssh\id_rsa.pub`
- sensible defaults for `PROJECT_NAME`, `CONTROL_PLANE_LOCATION`, `WORKER_LOCATION`, `WORKER_ZONE`, `WORKER_VM_SIZE`, and timeouts

## Values you still need to provide

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_ALLOWED_CHAT_ID`
- `MANAGED_IMAGE_ID` if you already have a gold image

These can stay blank for now because they will be created during deployment and then written back:

- `AZURE_STORAGE_ACCOUNT_URL`
- `AZURE_STORAGE_CONNECTION_STRING`
- `AZURE_SERVICE_BUS_NAMESPACE`
- `AZURE_SERVICE_BUS_CONNECTION_STRING`
- `AZURE_MANAGED_IDENTITY_CLIENT_ID`
- `AZURE_WORKER_VM_NAME` can keep the default unless you want a custom VM name

## 1. Get `TELEGRAM_BOT_TOKEN`

1. Open Telegram.
2. Search for `@BotFather`.
3. Send `/newbot`.
4. Follow the prompts to choose the bot name and username.
5. BotFather will reply with an HTTP API token.
6. Copy that token into:

```env
TELEGRAM_BOT_TOKEN=your-real-token
```

## 2. Get `TELEGRAM_ALLOWED_CHAT_ID`

Use your private bot chat as the only allowed chat for v1.

### Easiest way

1. Start a chat with your bot.
2. Send any message to it, for example:

```text
/start
```

3. In a browser, open:

```text
https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates
```

4. Find the latest message in the JSON response.
5. Copy `message.chat.id` into:

```env
TELEGRAM_ALLOWED_CHAT_ID=123456789
```

### If `getUpdates` returns nothing

1. Make sure you sent at least one direct message to the bot.
2. Refresh the URL again.
3. If you later configure the webhook, `getUpdates` may stop returning new updates; get the chat ID before switching fully to webhook mode, or temporarily delete the webhook with:

```powershell
Invoke-RestMethod "https://api.telegram.org/bot<YOUR_BOT_TOKEN>/deleteWebhook"
```

Then send a message to the bot again and retry `getUpdates`.

## 3. Get `MANAGED_IMAGE_ID`

If you do not already have a gold image, leave this blank and I can create it.

If you already created one, get the image ID with:

```powershell
az image list --query "[].{name:name, resourceGroup:resourceGroup, id:id}" -o table
```

Then copy the correct `id` into:

```env
MANAGED_IMAGE_ID=/subscriptions/.../resourceGroups/.../providers/Microsoft.Compute/images/...
```

## 4. Optional: tighten `ADMIN_CIDR`

Right now `ADMIN_CIDR=0.0.0.0/0`, which is open to the world for SSH.

If you want to lock it to your current public IP:

1. Open `https://ifconfig.me` or `https://api.ipify.org`.
2. Copy the IP.
3. Save it like:

```env
ADMIN_CIDR=203.0.113.10/32
```

## 5. Final check

When you finish, `./.env` should at minimum have:

```env
TELEGRAM_BOT_TOKEN=...
TELEGRAM_ALLOWED_CHAT_ID=...
TELEGRAM_WEBHOOK_SECRET=...
ADMIN_RETRY_TOKEN=...
AZURE_SUBSCRIPTION_ID=80d2563f-6de1-4cfa-9576-c3f85567e93d
ADMIN_PUBLIC_KEY_PATH=C:\Users\rm140\.ssh\id_rsa.pub
```

## What happens after this

Once `./.env` has the Telegram values, I can handle the next steps:

1. validate the env
2. provision the Azure resource group and infra
3. build or wire the managed image
4. deploy the Function App
5. configure the worker side
6. help set the Telegram webhook
