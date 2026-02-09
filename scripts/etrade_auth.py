#!/usr/bin/env python3
"""
E*Trade OAuth Setup Script

Runs the OAuth 1.0a flow interactively:
1. Gets a request token from E*Trade
2. Opens the authorization URL in your browser
3. You log in and authorize, then paste the verifier code
4. Exchanges for access token and saves it encrypted to disk
5. Tests the connection by listing your accounts

Usage:
    python scripts/etrade_auth.py
"""

import asyncio
import os
import sys
import webbrowser

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Load .env
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")


async def main():
    from backend.broker.oauth import ETradeOAuthManager, ETradeOAuthError
    from backend.broker.token_store import SecureTokenStore
    from backend.broker.client import ETradeClient
    from backend.broker.accounts import AccountOperations
    from backend.config import config

    print("=" * 60)
    print("  E*TRADE OAUTH SETUP")
    print("=" * 60)
    print()

    env = config.get("environment", "sandbox")
    base_url = config.get_etrade_base_url()
    consumer_key = config.get("etrade.consumer_key")

    print(f"  Environment:  {env}")
    print(f"  Base URL:     {base_url}")
    print(f"  Consumer Key: {consumer_key[:12]}..." if consumer_key else "  Consumer Key: NOT SET")
    print()

    if not consumer_key:
        print("ERROR: ETRADE_CONSUMER_KEY not set in .env")
        sys.exit(1)

    # Check for existing tokens
    store = SecureTokenStore()
    existing = await store.load_tokens()
    if existing and not existing.is_expired():
        print(f"  Existing valid tokens found (expires: {existing.expires_at})")
        print()
        answer = input("  Re-authenticate anyway? [y/N]: ").strip().lower()
        if answer != "y":
            print("\n  Using existing tokens. Testing connection...\n")
            manager = ETradeOAuthManager()
            manager.set_tokens(existing)
            client = ETradeClient(oauth_manager=manager, token_store=store)
            await _test_connection(client)
            await client.close()
            return

    # Step 1: Get request token
    print("  Step 1: Requesting token from E*Trade...")
    try:
        manager = ETradeOAuthManager()
        oauth_token, authorize_url = await manager.get_request_token()
    except ETradeOAuthError as e:
        print(f"\n  ERROR: {e}")
        print("\n  Check your ETRADE_CONSUMER_KEY and ETRADE_CONSUMER_SECRET in .env")
        sys.exit(1)

    print(f"  Request token: {oauth_token[:16]}...")
    print()

    # Step 2: Open authorization URL
    print("  Step 2: Opening E*Trade authorization page...")
    print()
    print(f"  URL: {authorize_url}")
    print()

    try:
        webbrowser.open(authorize_url)
        print("  (Browser should have opened automatically)")
    except Exception:
        print("  (Could not open browser - please visit the URL above manually)")

    print()
    print("  Instructions:")
    print("  1. Log in to your E*Trade account")
    print("  2. Click 'Accept' to authorize Woden")
    print("  3. Copy the verification code shown on screen")
    print()

    # Step 3: Get verifier from user
    verifier = input("  Enter verification code: ").strip()
    if not verifier:
        print("\n  ERROR: No verification code entered")
        sys.exit(1)

    # Step 4: Exchange for access token
    print()
    print("  Step 3: Exchanging for access token...")
    try:
        tokens = await manager.get_access_token(verifier)
    except ETradeOAuthError as e:
        print(f"\n  ERROR: {e}")
        print("  The verification code may have expired. Try again.")
        sys.exit(1)

    # Save tokens
    await store.save_tokens(tokens)
    print(f"  Access token obtained (expires: {tokens.expires_at})")
    print(f"  Tokens saved to: data/tokens/etrade_tokens.enc")
    print()

    # Step 5: Test connection
    print("  Step 4: Testing connection...")
    client = ETradeClient(oauth_manager=manager, token_store=store)
    await _test_connection(client)
    await client.close()


async def _test_connection(client: "ETradeClient"):
    """Test the connection by listing accounts and getting a quote."""
    from backend.broker.accounts import AccountOperations

    try:
        ops = AccountOperations(client)
        accounts = await ops.list_accounts()

        print()
        print("  " + "=" * 56)
        print("  CONNECTION SUCCESSFUL")
        print("  " + "=" * 56)
        print()
        print(f"  Found {len(accounts)} account(s):")
        for acc in accounts:
            print(f"    - {acc.account_name or acc.account_desc} ({acc.account_type})")
            print(f"      ID Key: {acc.account_id_key}")

        # Try to get balance for first account
        if accounts:
            try:
                balance = await ops.get_balance(accounts[0].account_id_key)
                print()
                print(f"  Account Balance:")
                print(f"    Total Value:    ${balance.total_account_value:,.2f}")
                print(f"    Cash Available: ${balance.cash_available_for_investment:,.2f}")
            except Exception as e:
                print(f"\n  (Could not get balance: {e})")

        # Try a quote
        try:
            quote_data = await client.get_quote(["AAPL"])
            quote_resp = quote_data.get("QuoteResponse", {})
            quotes = quote_resp.get("QuoteData", [])
            if quotes:
                q = quotes[0]
                all_data = q.get("All", {})
                print()
                print(f"  Market Quote Test:")
                print(f"    AAPL: ${all_data.get('lastTrade', 'N/A')}")
        except Exception as e:
            print(f"\n  (Could not get quote: {e})")

        print()
        print("  E*Trade is ready for Woden.")
        print()

    except Exception as e:
        print(f"\n  ERROR testing connection: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(main())
