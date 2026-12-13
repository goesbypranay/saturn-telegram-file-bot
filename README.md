# 🪐 Saturn File Bot — Self-Hosted Telegram File Sharing Bot

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Supported-2496ED?logo=docker&logoColor=white)
![SQLite](https://img.shields.io/badge/Database-SQLite-003B57?logo=sqlite)
![License](https://img.shields.io/badge/License-GPL--3.0-green)
![Version](https://img.shields.io/badge/Version-2.0.0-blue)
![Dependencies](https://img.shields.io/badge/Python_Dependencies-Zero-brightgreen)

Saturn is a lightweight, open-source, self-hosted Telegram file sharing and management bot built using Python, SQLite, Docker and the official Telegram Bot API.

It allows you to upload files, generate unique Telegram sharing links, distribute media through Telegram channels and manage users, files and permissions directly from Telegram.

Instead of downloading and storing large media files on your server, Saturn uses a private Telegram channel for media storage. Your server primarily handles application logic, file references, sharing links and administrative operations.

No MongoDB. No Pyrogram. No external Python packages. No separate web dashboard.

![Saturn welcome animation](welcome.gif)

---

## Why I Built Saturn

I wanted a Telegram file sharing bot that I could host on my own server, control independently and use without relying on somebody else's bot.

While exploring existing open-source Telegram file bots, I noticed that many implementations depended on external database services, outdated Telegram libraries or infrastructure that was unnecessary for my particular workflow.

My requirements were relatively straightforward:

- Upload a file and receive a unique sharing link.
- Attach that link to a Telegram channel post.
- Deliver the corresponding file when someone opens the link.
- Manage everything directly through Telegram.
- Keep server resource consumption low.
- Maintain control over who can upload and distribute files.

Saturn grew from those requirements.

It is designed for Telegram channel administrators, content creators, developers and communities looking for a self-hosted file distribution system.

---

## Features

### File Sharing and Management

- Generate unique sharing links for uploaded files.
- Share videos, photos, documents, audio, GIFs and supported Telegram media.
- Store media in a dedicated private Telegram channel.
- Deliver files using Telegram deep links.
- Share multiple files through a single batch link.
- Search registered files by name.
- Browse personal upload history.
- Detect duplicate uploads from the same uploader.
- Revoke existing sharing links.
- Configure sharing-link expiration.
- View file delivery statistics.

### Public Uploads

Saturn supports three configurable upload modes:

| Mode | Description |
| --- | --- |
| Private | Only the configured administrator can upload files. |
| Review | Users can submit files for administrator approval. |
| Public | Eligible user submissions automatically receive sharing links, subject to safeguards. |

Users must accept the upload and privacy rules before submitting files.

The administrator can change the upload mode directly from Telegram without restarting the application.

### Administration and Moderation

- Built-in Telegram administration panel.
- Separate administrator and public command menus.
- Telegram user ID-based administrator authentication.
- Uploader identification and submission records.
- Approval and rejection controls.
- Upload bans and full access bans.
- User unban functionality.
- Bulk revocation of an uploader's sharing links.
- Content reporting and report management.
- Emergency public upload shutdown.
- Configurable upload quotas and file-size limits.
- Administrative notifications inside the private storage channel.

### Configurable Expiration

Saturn supports two independent expiration mechanisms.

**Delivered message expiration**

The administrator can configure how long delivered file messages remain in a recipient's Telegram chat before the bot attempts to remove them.

**Sharing link expiration**

Sharing links can remain active indefinitely or expire after a configured number of days.

Message expiration does not delete the original media from the storage channel or invalidate its sharing link.

Scheduled message removals are persisted in SQLite so they can resume following an application restart.

Message deletion is best effort and subject to Telegram API restrictions. It cannot erase files that recipients have already downloaded or saved.

### Customization

- Custom welcome animation or GIF.
- Configurable upload policies.
- Adjustable message expiration.
- Adjustable sharing-link lifetime.
- Interactive administrator buttons.
- Independent public and administrator interfaces.

### Database and Reliability

- SQLite-based persistent storage.
- Automatic daily database backups.
- Manual backup command.
- Docker persistent volumes.
- Automatic container restart policy.
- Database migration support from the original version.
- Persistent user permissions, settings and sharing links.

---

## How Saturn Works

Saturn uses Telegram itself as the media storage infrastructure.

```mermaid
flowchart TD
    A[Administrator or authorized uploader] --> B[Saturn File Bot]
    B --> C[Private Telegram Storage Channel]
    B --> D[SQLite Database]
    D --> E[Unique Sharing Link]
    E --> F[Telegram Channel Post or Direct Link]
    F --> G[Recipient]
    G --> B
    C --> H[Requested File Delivery]
    B --> H
```

When an authorized user uploads a file:

1. Saturn receives the Telegram message.
2. The bot copies the media into the configured private storage channel.
3. SQLite records the storage message ID and related metadata.
4. Saturn generates a random sharing token.
5. The uploader receives a Telegram deep link.
6. A recipient opens the link.
7. Saturn validates the token and copies the requested media into the recipient's chat.

The actual media does not need to pass through the VPS filesystem.

This makes Saturn suitable for relatively small servers where storage, memory and bandwidth are limited.

---

## Telegram Channel Integration

Saturn can work alongside an existing Telegram post bot or any publishing tool that supports inline URL buttons.

For example, a channel administrator could prepare several versions of an authorized video:

- 360p
- 720p
- 1080p
- 2K

Each file receives its own sharing link. Those links can then be attached to separate buttons in a Telegram channel post.

Saturn delivers the file associated with the selected link.

Saturn does not perform video conversion or generate different resolutions automatically. Each version must be provided separately.

A typical sharing link looks like:

```text
https://t.me/YourBotUsername?start=UNIQUE_FILE_TOKEN
```

Keep the complete URL unchanged when adding it to a channel button.

---

## Technology Stack

| Component | Technology |
| --- | --- |
| Language | Python 3.12 |
| Telegram integration | Official Telegram Bot API |
| HTTP requests | Python standard library |
| Database | SQLite |
| Deployment | Docker |
| Container management | Docker Compose |
| Media storage | Private Telegram channel |
| Update processing | Long polling |
| Python package dependencies | None |
| Administration | Telegram commands and inline buttons |

Saturn does not require a public web server, domain name, webhook endpoint, MongoDB instance or external database service.

---

## Requirements

Before installing Saturn, you need:

- A Telegram account.
- A Telegram bot created using BotFather.
- A private Telegram channel for media storage.
- A Linux server or another Docker-compatible environment.
- Docker and Docker Compose.
- An internet connection capable of accessing the Telegram Bot API.

A dedicated high-performance server is not required for ordinary low-volume usage.

---

## Installation

### 1. Download the source code

Clone this repository using Git or download the source code as a ZIP from GitHub.

Open a terminal inside the project directory.

### 2. Create a Telegram bot

Open the official BotFather:

https://t.me/BotFather

Create a new bot and obtain its API token.

Keep this token private.

### 3. Create a private storage channel

Create a private Telegram channel and add your bot as an administrator.

Enable permission to post messages.

The storage channel must not have content protection enabled, because Saturn needs to copy authorized media from it.

Use this channel exclusively for storage and administrative records.

### 4. Configure environment variables

Create the environment configuration file:

```bash
cp .env.example .env
chmod 600 .env
nano .env
```

Enter your configuration:

```env
BOT_TOKEN=YOUR_BOT_TOKEN
OWNER_ID=0
STORAGE_CHANNEL_ID=0
```

| Variable | Purpose |
| --- | --- |
| BOT_TOKEN | Authenticates the application with Telegram. |
| OWNER_ID | Identifies the authorized administrator. |
| STORAGE_CHANNEL_ID | Identifies the private media storage channel. |

Never commit your actual `.env` file to GitHub.

### 5. Discover Telegram IDs

Saturn includes an ID discovery utility.

Run it while no other instance of the bot is polling Telegram:

```bash
docker compose run --rm --no-deps --build bot python setup_ids.py
```

Send `/start` to your bot using your administrator account.

Then publish a test message inside your private storage channel.

The utility will display candidate user and channel IDs.

Verify that both correspond to your own account and storage channel.

Stop the utility using `Ctrl+C` and enter the verified IDs in `.env`.

### 6. Start Saturn

```bash
docker compose up -d --build
```

Check whether the container is running:

```bash
docker compose ps
```

View application logs:

```bash
docker compose logs --tail=50 bot
```

Open your Telegram bot and send:

```text
/start
```

Then open the administration panel:

```text
/admin
```

Your Saturn installation is now ready for initial file-sharing tests.

---

## Configuration

Most application settings can be changed directly from Telegram.

Send `/settings` from the configured administrator account.

| Setting | Default |
| --- | --- |
| Upload mode | Review |
| Delivered message expiry | 20 seconds |
| Daily uploads per user | 10 |
| Total daily public uploads | 100 |
| Maximum public file size | 512 MiB |
| Sharing-link lifetime | Unlimited |
| Pending submission capacity | 200 |
| Maximum batch size | 10 files |

### Change upload mode

```text
/set mode private
/set mode approval
/set mode public
```

Review mode is recommended when accepting submissions from users you do not personally know.

### Change message expiration

```text
/set expiry 20
```

Disable delivered message expiration:

```text
/set expiry 0
```

### Configure sharing-link expiration

```text
/set link_days 7
```

New sharing links will expire after seven days.

Use zero for links without a configured expiration:

```text
/set link_days 0
```

### Configure upload limits

The updated v2.0.0 implementation supports zero as unlimited for daily upload quotas and the custom file-size limit.

```text
/set quota 0
/set global_quota 0
/set max_mb 0
```

Telegram API restrictions, pending submission capacity and abuse prevention controls still apply.

Operators should configure limits appropriate to their workload and moderation capacity.

### Configure the welcome GIF

Send:

```text
/welcome_gif
```

Then upload an animation within two minutes.

A Saturn-themed `welcome.gif` is included in the repository.

To remove the welcome animation:

```text
/gifoff
```

---

## Public Commands

| Command | Description |
| --- | --- |
| /start | Display the welcome message or retrieve a linked file. |
| /help | Display available commands. |
| /privacy | Read the privacy and upload policy. |
| /agree | Accept the upload policy. |
| /myfiles | Browse personal uploads. |
| /search NAME | Search personal files. |
| /batch | Create a sharing link for multiple files. |
| /report LINK REASON | Report shared content. |
| /id | Display your Telegram user ID. |

## Administrator Commands

| Command | Description |
| --- | --- |
| /admin | Open the administration panel. |
| /settings | View application settings. |
| /set KEY VALUE | Modify a setting. |
| /stats | View usage statistics. |
| /files | Browse registered files. |
| /pending | View submissions awaiting approval. |
| /approve TOKEN | Approve a submission. |
| /reject TOKEN | Reject a submission. |
| /users | View registered users. |
| /users ID | Inspect a particular user. |
| /ban ID upload | Prevent a user from uploading. |
| /ban ID full | Prevent a user from accessing the service. |
| /unban ID | Remove a user ban. |
| /revoke LINK | Disable a sharing link. |
| /revokeuser ID | Revoke an uploader's links. |
| /reports | View content reports. |
| /backup | Create a database backup. |
| /welcome_gif | Configure the welcome animation. |
| /gifoff | Disable the welcome animation. |

Administrator commands are independently authorized by the application, not merely hidden from the public command menu.

---

## Project Structure

```text
saturn-file-bot/
├── bot.py
├── setup_ids.py
├── test_bot.py
├── Dockerfile
├── compose.yaml
├── .env.example
├── .dockerignore
├── .gitignore
├── welcome.gif
├── LICENSE
└── README.md
```

- `bot.py` contains application logic, database operations, file management, authorization and Telegram integration.
- `setup_ids.py` helps discover the administrator and storage channel IDs.
- `test_bot.py` contains offline automated tests.
- `Dockerfile` defines the application container.
- `compose.yaml` configures deployment, persistent storage and restart behavior.
- `.env.example` provides the environment configuration template.

---

## Resource Consumption

Saturn was deployed and tested on an Ubuntu 24.04 LTS VPS with one virtual CPU and approximately 4 GB of RAM.

During one low-traffic measurement, the running application consumed approximately:

| Resource | Observed usage |
| --- | --- |
| RAM | 18 MiB |
| CPU | 0.02% |
| Database and backups | 384 KiB |

These are real deployment observations, not maximum-load benchmarks.

Actual resource consumption will depend on traffic, database growth, Telegram API response times and application workload.

---

## Storage and Backups

Saturn stores application data in a persistent Docker volume.

The SQLite database contains:

- File identifiers and storage message references.
- Sharing tokens.
- Uploader information.
- Administrative settings.
- Moderation records.
- Content reports.
- User bans.
- Delivery statistics.
- Scheduled message removals.

Actual videos, photos and other media remain on Telegram.

Automatic database backups are created daily, with retention of the latest 14 automatic backups.

Create a manual backup using:

```text
/backup
```

Database backups contain private information and should not be published.

A database backup does not recover media that has been removed from Telegram. Maintain independent, secure backups of important authorized content.

---

## Security and Privacy

Saturn identifies its administrator using the configured Telegram user ID.

Adding the bot to another channel does not change its configured storage destination or grant administrative privileges to another user.

The application uses random sharing tokens rather than exposing sequential storage message identifiers directly in sharing URLs.

Sharing links should still be treated as bearer links: anyone who obtains an active link may be able to retrieve its associated file unless access is otherwise restricted.

Additional safeguards include:

- Administrator-only management operations.
- Authorization checks for administrative buttons.
- Fixed storage-channel validation.
- User consent before public uploads.
- Content moderation and reporting.
- Upload and access bans.
- Configurable upload policies.
- Non-root Docker container execution.
- Persistent database storage.
- Basic request rate limiting.

Saturn does not provide end-to-end encryption, DRM or anonymous file hosting.

It has not undergone an independent comprehensive security audit.

Operators remain responsible for their deployment, user submissions, applicable privacy requirements and Telegram's terms.

---

## Testing

Run the automated test suite:

```bash
python -m unittest -v
```

The tests cover database operations, permissions, sharing-link retrieval, moderation, duplicate detection, expiration, migration and other application behaviors.

Offline tests use simulated Telegram API responses and real SQLite databases.

Live testing with Telegram clients remains necessary when modifying deployment settings or application behavior.

---

## Managing the Docker Container

View the container:

```bash
docker compose ps
```

View logs:

```bash
docker compose logs -f bot
```

Restart:

```bash
docker compose restart bot
```

Stop:

```bash
docker compose stop bot
```

Start:

```bash
docker compose start bot
```

Rebuild after source code changes:

```bash
docker compose up -d --build
```

Do not delete the persistent Docker volume unless you intentionally want to remove the database and its associated sharing records.

Run only one active polling instance for each bot token.

---

## Limitations

Saturn is deliberately lightweight.

It does not currently provide:

- A web-based administration dashboard.
- Automatic video transcoding.
- Independent cloud media storage.
- Guaranteed exactly-once message delivery.
- Guaranteed deletion at a precise second.
- Unlimited Telegram API throughput.
- Cross-user content-hash deduplication.

Duplicate detection uses Telegram's file identifiers and uploader information rather than inspecting the complete binary contents of every file.

Telegram API restrictions and service availability remain external dependencies.

---

## Responsible Use

Saturn is intended for distributing files that you own or are authorized to share.

Do not use it to distribute unauthorized copyrighted material, illegal content, malicious files or material that violates Telegram's terms.

Public uploads require appropriate moderation and operator oversight.

Message expiration does not exempt operators or users from platform rules or legal responsibilities.

---

## Contributing

Bug reports, suggestions, documentation improvements and code contributions are welcome.

When reporting a bug, include:

- Saturn version.
- Operating system.
- Docker version.
- Steps to reproduce the issue.
- Relevant application logs.
- Expected and actual behavior.

Remove bot tokens, Telegram sharing tokens, user information and other credentials before publishing logs or screenshots.

---

## Acknowledgements

Saturn was inspired by the storage-channel and deep-link file sharing workflow demonstrated by CodeXBotz File-Sharing-Bot.

Original reference project:

https://github.com/CodeXBotz/File-Sharing-Bot

Saturn is an independent implementation using Python's standard library, SQLite and the official Telegram Bot API.

It is not affiliated with Telegram or the original CodeXBotz project.

Official Telegram Bot API documentation:

https://core.telegram.org/bots/api

---

## License

Saturn File Bot is distributed under the GNU General Public License v3.0.

See the [LICENSE](LICENSE) file for the complete license terms.

---

Built independently for developers, Telegram communities and people who prefer to control their own infrastructure.