import asyncio

import httpx


class LoadTest:
    def __init__(
        self, url: str, from_user: str, to_user: str, amount: float, req_num: int = 100
    ):
        self.url = url
        self.from_user = from_user
        self.to_user = to_user
        self.amount = amount
        self.req_num = req_num

    def reset(self) -> bool:
        response = httpx.post("http://localhost:8000/api/reset/")

        if response.status_code == 200:
            return True

        return False

    async def send(self, client):
        data = {
            "from_user": self.from_user,
            "to_user": self.to_user,
            "amount": self.amount,
        }

        response = await client.post(self.url, data=data)
        return response.json()

    async def fire(self):
        async with httpx.AsyncClient() as client:
            return await asyncio.gather(
                *[self.send(client) for _ in range(self.req_num)],
                return_exceptions=True
            )


if __name__ == "__main__":
    naive_url = "http://localhost:8000/api/naive-transfer/"
    row_lock_url = "http://localhost:8000/api/row-lock-transfer/"
    atomic_url = "http://localhost:8000/api/atomic-transfer/"

    load_test = LoadTest(naive_url, "Yassine", "Mike", 1.00)
    load_test.reset()
    print(asyncio.run(load_test.fire()))
