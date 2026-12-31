import os
from plaid.legacy import ApiClient, Configuration, Environment
from plaid.legacy.api import plaid_api
from plaid.legacy.model.accounts_balance_get_request import AccountsBalanceGetRequest
from plaid.legacy.model.country_code import CountryCode
from plaid.legacy.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.legacy.model.link_token_create_request import LinkTokenCreateRequest
from plaid.legacy.model.link_token_create_request_user import LinkTokenCreateRequestUser
from plaid.legacy.model.products import Products


def build_plaid_client(env: str = "sandbox") -> plaid_api.PlaidApi:
    host_map = {
        "sandbox": Environment.Sandbox,
        "production": Environment.Production,
    }
    if env not in host_map:
        raise ValueError(f"Unsupported Plaid environment: {env}")
    configuration = Configuration(
        host=host_map[env],
        api_key={
            "clientId": os.environ["PLAID_CLIENT_ID"],
            "secret": os.environ["PLAID_SECRET"],
        },
    )
    return plaid_api.PlaidApi(ApiClient(configuration))


def create_link_token(client: plaid_api.PlaidApi, user_id: str, client_name: str = "Annon Trader") -> str:
    req = LinkTokenCreateRequest(
        user=LinkTokenCreateRequestUser(client_user_id=user_id),
        client_name=client_name,
        products=[Products("transactions")],
        country_codes=[CountryCode("US")],
        language="en",
    )
    return client.link_token_create(req)["link_token"]


def exchange_public_token(client: plaid_api.PlaidApi, public_token: str) -> dict:
    req = ItemPublicTokenExchangeRequest(public_token=public_token)
    resp = client.item_public_token_exchange(req)
    return {"access_token": resp["access_token"], "item_id": resp["item_id"]}


def get_available_cash(client: plaid_api.PlaidApi, access_token: str) -> list[dict]:
    req = AccountsBalanceGetRequest(access_token=access_token)
    resp = client.accounts_balance_get(req)
    return [
        {
            "account_id": acct["account_id"],
            "name": acct["name"],
            "mask": acct["mask"],
            "available": acct["balances"]["available"],
            "current": acct["balances"]["current"],
        }
        for acct in resp["accounts"]
    ]
