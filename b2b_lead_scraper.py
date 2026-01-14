import asyncio
import random
import pandas as pd
from playwright.async_api import async_playwright, Page

async def human_delay(min_seconds=1, max_seconds=3):
    """Introduces a random delay to mimic human behavior."""
    delay = random.uniform(min_seconds, max_seconds)
    await asyncio.sleep(delay)

async def search_business(page: Page, keyword: str, location: str):
    """Navigates to Google Maps and searches for the keyword in the location."""
    print(f"Navigating to Google Maps...")
    await page.goto("https://www.google.com/maps", timeout=60000)
    await human_delay(2, 4)

    search_query = f"{keyword} in {location}"
    print(f"Searching for: {search_query}")
    
    # Wait for the search box to be ready
    # Using more robust locator strategy
    try:
        search_box = page.get_by_role("searchbox")
        await search_box.wait_for(state="visible", timeout=10000)
        await search_box.fill(search_query)
        await human_delay(1, 2)
        
        # Press Enter to search (more robust than finding the button)
        await page.keyboard.press("Enter")
    except Exception as e:
        print(f"Search input failed, trying fallback: {e}")
        # Fallback to selector
        await page.fill('input#searchboxinput', search_query)
        await page.keyboard.press("Enter")
        
    await human_delay(3, 5)

async def scroll_results(page: Page):
    """Scrolls the results list to load more items."""
    print("Scrolling to load more results...")
    
    # The feed list usually has role="feed"
    feed_selector = 'div[role="feed"]'
    
    try:
        await page.wait_for_selector(feed_selector, timeout=10000)
    except:
        print("Could not find results feed. Checking if there are any results...")
        return

    # Scroll loop
    # We will try to scroll until end of list logic or a fixed number of times for safety
    # detecting "You've reached the end of the list" is tricky as it changes. 
    # For this robust script, we'll scroll multiple times and check if height changes.
    
    previous_height = 0
    no_change_count = 0
    max_scrolls = 20 # Safety limit to avoid infinite loops if it's very long
    
    for _ in range(max_scrolls):
        # Scroll to the bottom of the feed element
        # We execute JS to scroll the element
        # 'div[role="feed"]' is the container
        
        # Get current scroll height
        current_scroll_height = await page.evaluate(f'''
            document.querySelector('{feed_selector}').scrollHeight
        ''')

        # Scroll to bottom
        await page.evaluate(f'''
            const el = document.querySelector('{feed_selector}');
            el.scrollTop = el.scrollHeight;
        ''')
        
        await human_delay(2, 4) # Allow content to load
        
        new_scroll_height = await page.evaluate(f'''
            document.querySelector('{feed_selector}').scrollHeight
        ''')
        
        if new_scroll_height == previous_height:
            no_change_count += 1
            if no_change_count >= 3: # Stop if height hasn't changed for 3 iterations
                print("End of list reached or no new results loading.")
                break
        else:
            no_change_count = 0 # Reset if we loaded new content
            
        previous_height = new_scroll_height
        
        # Check for "You've reached the end" text (optional, but good for robustness)
        content = await page.content()
        if "You've reached the end of the list" in content:
             print("Found end of list marker.")
             break

async def extract_leads(page: Page):
    """Extracts business data from the loaded results."""
    print("Extracting data...")
    
    leads = []
    
    # Select all result items. 
    # Usually items are 'div.Nv2PK' (class name might change), or direct children of feed.
    # More robust: select by class that usually wraps the result card. 
    # We will iterate through all anchors that look like business links in the feed
    
    feed_selector = 'div[role="feed"]'
    # Wait for feed again just in case
    await page.wait_for_selector(feed_selector)
    
    # Get all result cards.
    # A common pattern for result cards is div[role="article"] or just the specific class structure
    # As of recent maps, div.Nv2PK is common for the container.
    # Let's try to get all simplified containers.
    
    # Strategy: Find all links that go to a place details
    # But we need metadata associated with them.
    # We will grab the result containers.
    
    results = await page.locator(f'{feed_selector} > div > div[role="article"]').all()
    
    if not results:
        # Fallback for different DOM structure
        results = await page.locator(f'{feed_selector} > div').all()

    print(f"Found {len(results)} potential listings. Processing...")

    for i, result in enumerate(results):
        try:
            # We must scroll the element into view to ensure it's rendered if virtualized logic is used,
            # though scrolling main feed usually handles it.
            # await result.scroll_into_view_if_needed() 
            
            text_content = await result.inner_text()
            if not text_content.strip():
                continue

            # Extract Name (usually the aria-label of the link or the first bold text)
            # Safe way: get the aria-label from the link inside the result
            link_locator = result.locator('a[href^="https://www.google.com/maps/place"]')
            if await link_locator.count() == 0:
                continue
                
            name = await link_locator.get_attribute('aria-label')
            if not name:
                # Fallback: Split text by newline and take first line
                name = text_content.split('\n')[0]
            
            # Extract Rating and Review Count
            # Usually found in a span with aria-label like "4.5 stars 100 Reviews"
            rating_locator = result.locator('span[role="img"]')
            rating_text = ""
            if await rating_locator.count() > 0:
                rating_text = await rating_locator.first.get_attribute('aria-label')
            
            rating = 0.0
            reviews = 0
            
            if rating_text:
                # Parse "4.5 stars 100 Reviews"
                # Sometimes it is just "4.5"
                try:
                    parts = rating_text.split()
                    rating = float(parts[0])
                    # Review count usually follows. Need to parse carefully.
                    # Look for the number in parentheses in the visible text if possible, 
                    # or from the aria label string structure.
                    
                    # Alternative approach for reviews:
                    # Look for text like "(123)" in the result text content
                    import re
                    # Finding number inside parenthesis which is typical for review count in text view
                    # or extracting from aria label if it says "X reviews"
                    
                    # Let's look for the review count in the full text of the card
                    # It usually appears as "4.5(123)" or "4.5 (123)"
                    match = re.search(r'\(([\d,]+)\)', text_content)
                    if match:
                        reviews_str = match.group(1).replace(',', '')
                        reviews = int(reviews_str)
                except:
                    pass
            
            # Filtering: Minimum 3 reviews
            if reviews < 3:
                continue

            # Phone and Website
            # These are harder to get from the list view without clicking.
            # However, sometimes they are present in the text content of the list item.
            # If not, we might need to click each item which is slow.
            # The user request asks for "Scrape ... Extract ... Phone Number, and Website URL".
            # In List View, phone and website are NOT always fully visible or available in the DOM 
            # without clicking, BUT scraping simply from list is much faster.
            # Let's try to extract from text first if possible.
            # Result text usually resembles:
            # "Business Name"
            # "4.8(123) · Category"
            # "Address · Open · Phone number"
            # "Website button" (often hidden or just an icon)
            
            # FOR ROBUSTNESS asking for Website often requires clicking.
            # BUT user asked for performance ("AsyncPlaywright for better performance").
            # Detailed extraction usually involves: Click item -> Wait for details panel -> Extract -> Go back.
            # This is slow.
            # Let's implement the "Click and Extract" method because extracting structured fields 
            # like Website/Phone reliably from the messy list text is error-prone.
            
            # Click the result to open details panel
            await link_locator.click()
            await human_delay(1, 2)
            
            # The details panel opens. We need to scrape from there.
            # Setup a locator for the details panel content
            # It usually has a role="main" and aria-label="{Business Name}"
            
            # Extract Phone
            # Look for button with startswith "tel:" or image with phone icon
            phone = "N/A"
            try:
                # Common selector for phone button: button[data-item-id^="phone"]
                # or finding element with text that looks like phone
                phone_btn = page.locator('button[data-tooltip="Copy phone number"]')
                if await phone_btn.count() > 0:
                     phone = await phone_btn.get_attribute('aria-label') # "Phone: +1 234..."
                     if phone:
                         phone = phone.replace('Phone: ', '').strip()
                else: 
                     # search in all buttons for phone icon/text
                     # Pattern: button containing text matching phone regex? 
                     # Simpler: Look for buttons with data-item-id="address" sibling or similar
                     # Let's grab all text from buttons with generic icons
                     pass
            except:
                pass

            if phone == "N/A":
                # Fallback: look for text that starts with + or looks like a phone in the details text
                # This is risky. Let's try to find the specific section.
                # Buttons usually have data-item-id="phone:..."
                phone_locator = page.locator('button[data-item-id^="phone:"]')
                if await phone_locator.count() > 0:
                    phone = await phone_locator.first.get_attribute('data-item-id')
                    phone = phone.replace('phone:', '').strip()
            
            # Extract Website
            website = "N/A"
            try:
                # Look for website button. Usually data-item-id="authority"
                website_btn = page.locator('a[data-item-id="authority"]')
                if await website_btn.count() > 0:
                    website = await website_btn.get_attribute('href')
            except:
                pass
                
            lead = {
                'Business Name': name,
                'Phone Number': phone,
                'Website URL': website,
                'Rating': rating,
                'Reviews': reviews
            }
            leads.append(lead)
            print(f"Extracted: {name} | {reviews} reviews")
            
        except Exception as e:
            print(f"Error extracting listing {i}: {e}")
            continue
            
    return leads

def save_to_csv(data: list):
    """Saves the extracted data to leads.csv."""
    if not data:
        print("No leads to save.")
        return

    df = pd.DataFrame(data)
    # Remove duplicates
    df.drop_duplicates(subset=['Business Name', 'Phone Number'], inplace=True)
    
    filename = 'leads.csv'
    df.to_csv(filename, index=False)
    print(f"Successfully saved {len(df)} leads to {filename}")

async def main():
    print("Welcome to B2B Lead Scraper")
    keyword = input("Enter Search Keyword (e.g., Plumbers): ").strip()
    location = input("Enter Location (e.g., New York): ").strip()
    
    if not keyword or not location:
        print("Keyword and Location are required!")
        return

    async with async_playwright() as p:
        # Launch browser
        # headless=False as per requirements/best practices for maps to avoid quick blocks
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context(
            viewport={'width': 1280, 'height': 800},
            user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
        page = await context.new_page()

        try:
            await search_business(page, keyword, location)
            await scroll_results(page)
            leads = await extract_leads(page)
            save_to_csv(leads)
        except Exception as e:
            print(f"An error occurred: {e}")
        finally:
            print("Closing browser...")
            await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
