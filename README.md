# HiBob-to-Timewatch Absence Sync

Automatically syncs approved time-off requests from [HiBob](https://www.hibob.com/) into [Timewatch](https://www.timewatch.co.il/) attendance system.

- **New/updated** approved requests are imported into Timewatch
- **Cancelled/deleted** requests are removed from Timewatch
- Dry-run mode to preview changes before pushing
- State tracking to avoid duplicate syncs

## Prerequisites

- Python 3.10+
- A HiBob API service user with Time Off read permissions
- Timewatch API access (company ID, username, password, whitelisted IP)

### HiBob Permissions

The service user needs these permissions at minimum:

| Permission | Path in Bob Admin |
|---|---|
| See who's out | People's Data > Time off > See who's out today > See who's out |
| Private requests | People's Data > Time off > See who's out today > See who's out because of a private policy |
| Timewatch ID | People's Data > Payroll (or custom category) > View |
| Employee names | People's Data > Root > View all employees' Root sections |
| Access scope | Access data for > Everyone |

Run `bash verify_permissions.sh` to check which permissions are correctly set.

### Timewatch Requirements

Contact Timewatch support to:
1. Get your **Company ID**, **Username**, and **Password** for the API
2. Whitelist the **IP address** that will run this script
3. Get the **absence codes** for your leave types (vacation, sick, etc.)

## Setup

```bash
# Clone the repository
git clone <repo-url>
cd HiBob-Timewatch

# Install dependencies
pip install -r requirements.txt

# Create your .env file from the template
cp .env.example .env
# Edit .env with your actual credentials
```

### Configure .env

```
HIBOB_SERVICE_ID=SERVICE-XXXXX
HIBOB_TOKEN=your_hibob_api_token
TIMEWATCH_COMPANY_ID=your_company_id
TIMEWATCH_USERNAME=your_username
TIMEWATCH_PASSWORD=your_password
```

### Configure config.yaml

Map each HiBob policy type to a Timewatch absence code. Replace the placeholder values with your actual Timewatch codes:

```yaml
absence_codes:
  Vacation: 1        # Replace with your Timewatch vacation code
  Sick: 2            # Replace with your Timewatch sick code
  PTO: 1
  "Military Reserve Duty (Miluim)": 3
  # ... add all your policy types

display_name_codes:
  "Out of office": 1  # Custom display name for Vacation
```

## Usage

```bash
# Preview what would be synced (no changes made)
python -m src --dry-run

# Run the sync
python -m src

# Sync only a specific date range
python -m src --from 2026-04-01 --to 2026-04-30

# Verbose output (debug logging)
python -m src --verbose

# Combine flags
python -m src --dry-run --from 2026-04-01 --to 2026-04-30 -v
```

## How It Works

1. **Fetch changes from HiBob** -- calls `/timeoff/requests/changes` to get new, updated, or cancelled requests since the last sync
2. **Map employees** -- joins HiBob employee IDs to Timewatch employee numbers via the Shiklulit custom field
3. **Build sync plan** -- determines which dates need upserts (new/updated) or deletes (cancelled) in Timewatch
4. **Push to Timewatch** -- calls the Timewatch Import Absences API for each date
5. **Save state** -- records what was synced in `sync_state.json` to avoid reprocessing

On the first run, it looks back 90 days (configurable via `sync.lookback_days` in config.yaml).

## Project Structure

```
HiBob-Timewatch/
  .env.example               Environment variable template
  .gitignore                 Git ignore rules
  config.yaml                Absence code mapping and settings
  requirements.txt           Python dependencies
  verify_permissions.sh      HiBob permission checker script
  HIBOB_PERMISSIONS_GUIDE.md Permission setup guide
  README.md                  This file
  src/
    __init__.py
    __main__.py              Allows `python -m src`
    main.py                  CLI entry point
    config.py                Config and env loader
    logger.py                Logging setup
    models.py                Data classes
    hibob_client.py          HiBob API client
    timewatch_client.py      Timewatch API client
    sync_engine.py           Core sync logic
  logs/
    sync.log                 Auto-generated log file
```

## Timewatch API Response Codes

| Code | Meaning |
|---|---|
| 200 | Success |
| 1300 | Data transmission is blocked |
| 1301 | Unauthorized IP address |
| 1302 | Invalid username/password |
| 1307 | Employee number not found |
| 1311 | Invalid absence date format |
| 1314 | Invalid absence code |
| 1316 | Cannot delete -- no absence on this date |
| 1317 | Cannot update data in a closed month |
| 1318 | Cannot update data more than a year ahead |

Full list of codes is documented in `src/timewatch_client.py`.

## Logging

Logs are written to both the console and `logs/sync.log`. Use `--verbose` for debug-level output. Each sync run logs:

- Number of employees fetched and how many have Timewatch IDs
- Number of time-off changes found
- Sync plan (upserts and deletes)
- Per-request Timewatch response codes
- Final summary (OK / failed / skipped)

## Troubleshooting

**Empty results from HiBob?**
Run `bash verify_permissions.sh` to check the service user permissions.

**Timewatch returns 1301?**
Your IP address is not whitelisted. Contact Timewatch support.

**Timewatch returns 1314?**
The absence code in `config.yaml` doesn't match a valid code in Timewatch. Contact Timewatch support for the correct codes.

**Timewatch returns 1317?**
The month is closed in Timewatch. A manager needs to reopen it.
