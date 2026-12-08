import asyncio
from client import ApiClient

api = ApiClient("http://127.0.0.1:5019")
profile = api.core_api_v2_save_profile("local", "defense")
reply = asyncio.run(api.submit_and_wait("Привет, XZ!", profile["key"]))

print(reply["stage"], reply["response"])
