"""Async API: several pages in parallel in one browser.

    python async_basic.py URL [URL ...]
"""

import asyncio
import sys

from enigmabrowser import launch_async


async def title(browser, url: str) -> str:
    page = await browser.new_page()
    try:
        await page.goto(url)
        return await page.title()
    finally:
        await page.close()


async def main(urls: list[str]) -> None:
    async with await launch_async() as browser:
        for url, result in zip(urls, await asyncio.gather(*(title(browser, u) for u in urls))):
            print(f"{url}: {result!r}")


asyncio.run(main(sys.argv[1:] or ["https://example.com"]))
