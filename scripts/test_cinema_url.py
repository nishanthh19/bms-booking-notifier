import asyncio, sys
sys.path.insert(0, '.')
from app.bms.session import session_manager

js = """() => {
    const movieLinks = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
    return {
        url: window.location.href,
        title: document.title,
        count: movieLinks.length,
        sample: movieLinks.slice(0, 5).map(a => a.href)
    };
}"""

async def test():
    url = 'https://in.bookmyshow.com/cinemas/coimbatore/slug/BWCB'
    data = await session_manager.evaluate_in_page(url, js)
    print('Result for cinema URL:', data)

if __name__ == '__main__':
    asyncio.run(test())
