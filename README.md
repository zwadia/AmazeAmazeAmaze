# AmazeAmazeAmaze

Team AmazeAmazeAmaze: Space Race agents for the Systems of Intelligence hackathon (2026-12-12).

## Setup

1. Copy `.env.example` to `.env` and paste in the team token. The token is shared privately between teammates and must never be committed.
2. Load it into your shell:

   ```bash
   set -a && . ./.env && set +a
   ```

3. Check that the token works:

   ```bash
   curl -fsSL -H "Authorization: Bearer $SPACERACE_API_TOKEN" \
     "$SPACERACE_API_URL/v1/company/whoami" | jq '{company_id, cash_usd, home_spaceport_id}'
   ```

## Our company

- Company: AmazeAmazeAmaze (`co-36922`)
- Home spaceport: `earth_cornwall` (Spaceport Cornwall, latitude 50.44°, launch azimuth corridor -20° to 115°)
- Starting cash: $4,000,000
- Starting hardware, limits and costs to avoid: [docs/starting-hardware.md](docs/starting-hardware.md)

## Links

- Event site and quickstart: https://mntnview-hack.durableintel.com/quickstart
- Match server API: https://space-race.durableintel.com
- API docs index: https://space-race.durableintel.com/docs

## Ground rules

- The team is already registered. Do not call `POST /v1/register` again: the server allows duplicate names, so a second call creates a second company.
- `.env` and `.mcp.json` hold the team token and are gitignored. Keep the token out of commits, issues and public channels.
