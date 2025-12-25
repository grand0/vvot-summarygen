import requests
from urllib.parse import quote


class YandexDiskClient:
    def get_public_key(self, url):
        encoded_url = quote(url, safe="")
        response = requests.get(
            f"https://cloud-api.yandex.net/v1/disk/public/resources"
            f"?public_key={encoded_url}"
        )
        data = response.json()
        if response.status_code == 200:
            return data["public_key"]
        else:
            raise RuntimeError(data.get("message", "Unknown error"))
    
    
    def get_direct_url(self, public_key):
        encoded_key = quote(public_key, safe="")
        response = requests.get(
            f"https://cloud-api.yandex.net/v1/disk/public/resources/download"
            f"?public_key={encoded_key}"
        )
        data = response.json()
        
        if response.status_code == 200:
            return data["href"]
        else:
            raise RuntimeError(data.get("message", "Unknown error"))
        