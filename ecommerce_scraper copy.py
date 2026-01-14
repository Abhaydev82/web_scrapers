import requests
from bs4 import BeautifulSoup
import csv
import time
import logging
from urllib.parse import urljoin

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("scraper.log"),
        logging.StreamHandler()
    ]
)

class BookstoreScraper:
    """
    A robust scraper for extracting book data from books.toscrape.com.
    Designed to be modular and production-ready.
    """
    
    BASE_URL = "http://books.toscrape.com/"
    
    # Headers to mimic a real browser
    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    def __init__(self, output_file="books.csv"):
        self.output_file = output_file
        self.session = requests.Session()
        self.session.headers.update(self.HEADERS)
        
        # Initialize CSV file with headers
        self._init_csv()

    def _init_csv(self):
        """Initializes the CSV file with headers."""
        try:
            with open(self.output_file, mode='w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(['Product Title', 'Price', 'UPC', 'Availability', 'Product URL'])
        except IOError as e:
            logging.error(f"Failed to initialize CSV file: {e}")
            raise

    def fetch_page(self, url):
        """
        Fetches a URL with error handling.
        
        Args:
            url (str): The URL to fetch.
            
        Returns:
            BeautifulSoup object or None if the request failed.
        """
        try:
            response = self.session.get(url, timeout=10)
            response.raise_for_status()
            return BeautifulSoup(response.text, 'html.parser')
        except requests.exceptions.RequestException as e:
            logging.error(f"Error fetching URL {url}: {e}")
            return None

    def parse_product_page(self, product_url):
        """
        Scrapes detailed information from a single product page.
        
        Args:
            product_url (str): The full URL of the product page.
            
        Returns:
            dict: A dictionary containing product details or None if parsing fails.
        """
        soup = self.fetch_page(product_url)
        if not soup:
            return None

        try:
            # Extract Product Title
            title_tag = soup.find('h1')
            title = title_tag.get_text(strip=True) if title_tag else "N/A"

            # Extract Price
            price_tag = soup.find('p', class_='price_color')
            price = price_tag.get_text(strip=True) if price_tag else "N/A"
            # Clean currency symbol specifically if it is weird character, though standard text is usually fine.
            # books.toscrape often has weird characters for £ like Â£ in some encodings, 
            # but requests+bs4 usually handle UTF-8 fine. 

            # Extract Availability
            availability_tag = soup.find('p', class_='instock availability')
            availability = availability_tag.get_text(strip=True) if availability_tag else "N/A"

            # Extract UPC (typically in the table under Product Information)
            upc = "N/A"
            table = soup.find('table', class_='table table-striped')
            if table:
                rows = table.find_all('tr')
                for row in rows:
                    header = row.find('th')
                    if header and header.get_text(strip=True) == "UPC":
                        upc = row.find('td').get_text(strip=True)
                        break
            
            return {
                'Product Title': title,
                'Price': price,
                'UPC': upc,
                'Availability': availability,
                'Product URL': product_url
            }

        except Exception as e:
            logging.error(f"Error parsing product page {product_url}: {e}")
            return None

    def save_product(self, product_data):
        """Appends a single product's data to the CSV file."""
        if not product_data:
            return

        try:
            with open(self.output_file, mode='a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    product_data['Product Title'],
                    product_data['Price'],
                    product_data['UPC'],
                    product_data['Availability'],
                    product_data['Product URL']
                ])
        except IOError as e:
            logging.error(f"Error saving data to CSV: {e}")

    def crawl(self, max_pages=None):
        """
        Main crawling loop. Iterates through catalogue pages.
        
        Args:
            max_pages (int, optional): Limit the number of pages to scrape. Useful for testing.
        """
        current_url = urljoin(self.BASE_URL, "catalogue/page-1.html")
        # Note: The site root redirects to catalogue/something mostly, but direct paging works best on catalogue/page-X.html
        # or following the 'next' button.
        
        # If we start at base_url, we might need to find the correct starting catalogue link.
        # "catalogue/page-1.html" is a safe direct entry for this specific site.
        
        # For this specific task, I'll start at the main index to be safe.
        current_url = self.BASE_URL
        
        pages_scraped = 0
        
        logging.info(f"Starting crawl at {current_url}")

        while current_url:
            if max_pages and pages_scraped >= max_pages:
                logging.info(f"Reached max pages limit ({max_pages}). Stopping.")
                break

            logging.info(f"Scraping Listing Page: {current_url}")
            soup = self.fetch_page(current_url)
            if not soup:
                logging.error(f"Failed to retrieve page {current_url}. Aborting crawl.")
                break

            # Find all product links on the listing page
            # Products are usually in <article class="product_pod"> -> h3 -> a
            articles = soup.find_all('article', class_='product_pod')
            
            for article in articles:
                h3 = article.find('h3')
                if h3:
                    link = h3.find('a')
                    if link and link.get('href'):
                        # Resolve relative URL
                        product_relative_url = link.get('href')
                        product_full_url = urljoin(current_url, product_relative_url)
                        
                        logging.info(f"Examples Found: {product_full_url} - Fetching details...")
                        
                        # Go to product page and scrape details
                        product_data = self.parse_product_page(product_full_url)
                        if product_data:
                            self.save_product(product_data)
                            logging.info(f"Saved: {product_data['Product Title']}")
                        
                        # Politeness delay
                        # time.sleep(0.5) 

            pages_scraped += 1

            # Find 'Next' button
            # <li class="next"><a href="page-2.html">next</a></li>
            next_li = soup.find('li', class_='next')
            if next_li:
                next_link = next_li.find('a')
                if next_link and next_link.get('href'):
                    current_url = urljoin(current_url, next_link.get('href'))
                    # Politeness delay between listing pages
                    time.sleep(1)
                else:
                    current_url = None
            else:
                logging.info("No 'Next' button found. Crawl complete.")
                current_url = None

if __name__ == "__main__":
    # To limit the crawl for testing, pass max_pages (e.g., scraper.crawl(max_pages=2))
    # For full crawl, leave argument empty.
    scraper = BookstoreScraper()
    scraper.crawl()
