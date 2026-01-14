import time
import random
import pandas as pd
from playwright.sync_api import sync_playwright, TimeoutError


TARGET_URL = "https://www.app.edu.gov.on.ca/eng/sift/index.asp"
OUTPUT_FILE = "ontario_elementary_schools.xlsx"

# 7 Different User Agents to mimic different devices (Desktop & Mobile)
USER_AGENTS = [
    # Windows 10 - Chrome
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    # macOS - Safari
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    # Windows 10 - Firefox
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/115.0",
    # macOS - Chrome
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    # Linux - Firefox
    "Mozilla/5.0 (X11; Linux x86_64; rv:102.0) Gecko/20100101 Firefox/102.0",
    # iPhone - Safari mobile
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    # Android - Chrome mobile
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Mobile Safari/537.36"
]

def random_sleep(min_seconds=0.40, max_seconds=1.0):
    """
    Sleeps for a random duration to mimic human behavior and avoid blocking.
    """
    sleep_time = random.uniform(min_seconds, max_seconds)
    time.sleep(sleep_time)

import re

def extract_school_details(context, detail_url):
    """
    Opens a new page (tab) to scrape detailed information for a specific school.
    Closes the page afterwards to preserve resource usage and session boundaries.
    """
    page = context.new_page()
    details = {}
    
    try:
        page.goto(detail_url)  # Removed wait_until="domcontentloaded" to let the robust logic handle waits if needed, though default is 'load'
        print(f"    -> Scraping details from: {detail_url}...")
        
        # Allow content to load
        # page.wait_for_load_state("domcontentloaded") # Good practice to wait for DOM
        random_sleep(0.5, 3)

        # --- 1. ROBUST EXTRACTOR FUNCTION ---
        def get_clean_value(label):
            """Finds a label (e.g. 'Fax:') and gets the text immediately following it."""
            try:
                # Strategy: Find the word "Fax", get the whole line, remove the word "Fax"
                # This handles cases where the structure is messy
                full_text = page.get_by_text(label, exact=False).first.locator("..").inner_text()
                
                # Remove the label itself (case insensitive)
                clean_text = re.sub(f"(?i){label}[:.]?", "", full_text).strip()
                return clean_text
            except:
                return "N/A"

        # --- 2. SPECIFIC ADDRESS FIX ---
        # Addresses are often multiline. We grab the whole block.
        try:
            # Look for the "Address" label, grab parent, take all text
            raw_address = page.get_by_text("Address", exact=False).first.locator("..").inner_text()
            # Clean it: Remove "Address:" and extra newlines
            details["Address"] = raw_address.replace("Address:", "").replace("\n", ", ").strip()
        except:
            details["Address"] = "N/A"

        # --- 3. THE MISSING MONEY FIELDS ---
        details["Phone"] = get_clean_value("Phone")
        details["Fax"] = get_clean_value("Fax")          # <--- Critical for client
        details["Board"] = get_clean_value("Board")
        details["Level"] = get_clean_value("Level")
        details["Grades"] = get_clean_value("Grades")    # <--- Critical
        details["Enrollment"] = get_clean_value("Enrolment") # Note: Canada often spells it 'Enrolment'
        details["Language"] = get_clean_value("Language")
        
        # --- 4. WEBSITE URL FIX ---
        try:
            # Finds the link inside the 'Contact' area that isn't the map
            # We look for an 'a' tag that has 'http' but isn't a map link
            website_elem = page.locator("a[href^='http']").filter(has_text="Website").first
            details["School Website"] = website_elem.get_attribute("href")
        except:
            details["School Website"] = "N/A"

    except Exception as e:
        print(f"    [!] Error extracting details: {e}")
        details['Error'] = str(e)
    finally:
        page.close()
    
    return details

def run_scraper():
    """
    Main execution function.
    """
    results_data = []

    # Select a random User Agent for this session (Stealth)
    selected_ua = random.choice(USER_AGENTS)
    print(f"Initializing scraper with User-Agent: {selected_ua}")

    with sync_playwright() as p:
        # Launch browser - headless=False to monitor
        browser = p.chromium.launch(headless=False)
        
        # Create context with the rotated user agent
        context = browser.new_context(
            user_agent=selected_ua,
            viewport={'width': 1280, 'height': 720}
        )
        
        # Main navigation page (persists for pagination)
        page = context.new_page()

        try:
            # ------------------------------------------------------------------
            # STEP 1: DISCOVER CITIES
            # ------------------------------------------------------------------
            print(f"Navigating to {TARGET_URL} to discover cities...")
            page.goto(TARGET_URL)
            random_sleep(1, 4)
            
            # Navigate to Municipality Search
            page.get_by_role("link", name="Elementary").click()
            random_sleep(1)
            page.get_by_role("link", name="Municipality").click()
            random_sleep(2) # Wait for dropdown to populate/appear
            
            # Locate the City Dropdown
            # Heuristic: Find all selects, pick the one with many options (likely the city list)
            # or the one that is visible.
            selects = page.locator("select").all()
            city_select_index = -1
            city_options = []
            
            print(f"Found {len(selects)} dropdowns. analyzing...")
            
            for idx, s in enumerate(selects):
                if not s.is_visible(): continue
                opts = s.locator("option").all()
                if len(opts) > 10: # Assuming there are many cities
                    city_select_index = idx
                    # Extract values: (value, label)
                    for opt in opts:
                        val = opt.get_attribute("value")
                        text = opt.inner_text().strip()
                        # specific exclude logic for placeholders
                        if val and text and "Select" not in text and "Choose" not in text:
                            city_options.append(val)
                    break
            
            if not city_options:
                print("Could not find a populated City dropdown. Trying generic fallback (first visible select).")
                # Fallback to the first visible select if heuristic failed
                if selects:
                    city_select_index = 0
                    opts = selects[0].locator("option").all()
                    for opt in opts:
                        val = opt.get_attribute("value")
                        if val: city_options.append(val)

            # Limit to first 5 cities as requested
            # city_options = city_options[:5]
            print(f"--> Found {len(city_options)} cities to scrape (No Limit).")
            
            # ------------------------------------------------------------------
            # STEP 2: LOOP THROUGH CITIES
            # ------------------------------------------------------------------
            
            for city_idx, city_val in enumerate(city_options):
                print(f"\n=== Processing City {city_idx + 1}/{len(city_options)} (Value: {city_val}) ===")
                
                try:
                    # Re-navigate to refresh state for each city (Robustness)
                    page.goto(TARGET_URL)
                    page.get_by_role("link", name="Elementary").click()
                    page.get_by_role("link", name="Municipality").click()
                    random_sleep(0.5, 4)
                    
                    # Select the city
                    # We use the specific index found earlier or re-find the select
                    # To be safe, we re-find the select matching our heuristic or just the first visible one if we used that
                    # Simplified: Just grab the one that has this value? 
                    # Better: Just grab all visible selects and try to select_option on the right one.
                    
                    target_select = page.locator("select").nth(city_select_index)
                    target_select.select_option(value=city_val)
                    random_sleep(0.5)
                    
                    # Click GO
                    print(f"Clicking GO for {city_val}...")
                    page.get_by_role("button", name="GO").click()
                    
                    # -------------------------------------------------------
                    # THE CRITICAL FIX (Do not ignore this)
                    # -------------------------------------------------------
                    print("   ⏳ Waiting for Government Server...")
                    try:
                        page.wait_for_load_state("networkidle", timeout=10000)  # Wait for spinning to stop
                    except:
                        pass
                    time.sleep(4)  # Force a 4-second pause. ABSOLUTELY MANDATORY.
                    # -------------------------------------------------------

                    # Debug: Take a picture so we know if it worked
                    try:
                        safe_val = "".join(x for x in city_val if x.isalnum() or x in "._-")
                        page.screenshot(path=f"debug_{safe_val}.png")
                    except Exception as e:
                        print(f"Warning: Could not save screenshot: {e}")
                    
                    # --- PAGINATION & EXTRACTION LOOP (Per City) ---
                    page_num = 1
                    while True:
                        print(f"   --- Page {page_num} ---")
                        
                        # Check for results
                        try:
                            # Quick check if any results exist
                            page.wait_for_selector("a[href*='schoolProfile']", timeout=3000)
                        except TimeoutError:
                            print("   No schools found/End of list for this city.")
                            break

                        school_links = page.locator("a[href*='schoolProfile']").all()
                        print(f"   Found {len(school_links)} schools.")

                        # Extract basic info
                        page_schools = []
                        for link in school_links:
                            name = link.inner_text().strip()
                            url_suffix = link.get_attribute("href")
                            if url_suffix.startswith("http"):
                                full_url = url_suffix
                            else:
                                base = TARGET_URL.rsplit('/', 1)[0] 
                                full_url = f"{base}/{url_suffix}"
                            
                            # Add City context to data
                            page_schools.append({"School Name": name, "URL": full_url, "City_ID": city_val})

                        # Deep Dive
                        for s_idx, school in enumerate(page_schools):
                            # Check if we already have this URL to avoid duplicates? (Optional)
                            print(f"   [{s_idx+1}/{len(page_schools)}] Scraping: {school['School Name']}")
                            try:
                                details = extract_school_details(context, school['URL'])
                                school.update(details)
                                results_data.append(school)
                                
                                # ---------------- SAFETY SAVE (THE FIX) ----------------
                                # This saves the file immediately after getting the data.
                                # If the script crashes, you lose NOTHING.
                                pd.DataFrame(results_data).to_excel("ontario_REALTIME_SAVE.xlsx", index=False)
                                print(f"   💾 Saved! Total schools secured: {len(results_data)}")
                                # -------------------------------------------------------

                            except Exception as e:
                                print(f"   Error scraping school: {e}")
                            
                            random_sleep(1, 2)
                        
                        # Pagination - Next Button
                        next_button = page.get_by_role("link", name="Next")
                        if not next_button.is_visible():
                            next_button = page.get_by_text("Next", exact=True)
                        
                        if next_button.is_visible(): # Assume enabled if link is visible
                            print("   -> Next Page")
                            with page.expect_navigation(timeout=10000):
                                next_button.click()
                            page.wait_for_load_state("networkidle")
                            page_num += 1
                            random_sleep(2)
                        else:
                            break
                            
                except Exception as e:
                    print(f"Error processing city {city_val}: {e}")
                    continue

        except Exception as e:
            print(f"Critical Error during main execution: {e}")
        finally:
            browser.close()
            print("Browser closed.")

    # --- SAVE OUTPUT ---
    if results_data:
        print(f"Scraping complete. Collected {len(results_data)} schools.")
        try:
            df = pd.DataFrame(results_data)
            df.to_excel(OUTPUT_FILE, index=False)
            print(f"Data saved successfully to {OUTPUT_FILE}")
        except Exception as e:
            print(f"Error saving data: {e}")
    else:
        print("No data collected.")

if __name__ == "__main__":
    run_scraper()
