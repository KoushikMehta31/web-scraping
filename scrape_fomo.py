#!/usr/bin/env python3
"""
Fomo.ai Web Scraper
====================
This script scrapes blog posts from fomo.ai website.

Features:
- Fetches blog URLs from sitemap.xml
- Extracts title, author, category/tags, key takeaways, and full content
- Cleans HTML and converts to Markdown format
- Handles errors gracefully (timeouts, missing fields)
- Saves all blogs to a single Markdown file

Author: Expert Python Web Scraping Engineer
"""

import requests
from bs4 import BeautifulSoup
import xml.etree.ElementTree as ET
import re
import os
import time
from urllib.parse import urljoin
from typing import Dict, List, Optional, Tuple
import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Constants
SITEMAP_URL = "https://fomo.ai/post-sitemap.xml"
BASE_URL = "https://fomo.ai"
OUTPUT_DIR = "fomo_scraped_data"
OUTPUT_FILE = "posts.md"

# Request headers to mimic a browser (Googlebot for sitemap, regular for pages)
HEADERS_SITEMAP = {
    'User-Agent': 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)',
    'Accept': 'text/xml,application/xml,*/*',
    'Accept-Language': 'en-US,en;q=0.5',
}

HEADERS_PAGE = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.5',
    'Accept-Encoding': 'gzip, deflate, br',
    'Connection': 'keep-alive',
}

# Request timeout in seconds
TIMEOUT = 30

# Delay between requests to avoid overwhelming the server (in seconds)
REQUEST_DELAY = 1


def fetch_url(url: str, timeout: int = TIMEOUT) -> Optional[requests.Response]:
    """
    Fetch a URL with error handling.
    
    Args:
        url: The URL to fetch
        timeout: Request timeout in seconds
        
    Returns:
        Response object if successful, None otherwise
    """
    try:
        response = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
        response.raise_for_status()
        return response
    except requests.exceptions.Timeout:
        logger.error(f"Timeout fetching: {url}")
    except requests.exceptions.HTTPError as e:
        logger.error(f"HTTP error fetching {url}: {e}")
    except requests.exceptions.RequestException as e:
        logger.error(f"Request error fetching {url}: {e}")
    return None


def fetch_url_text(url: str, timeout: int = TIMEOUT) -> Optional[str]:
    """
    Fetch URL and return text content using curl as primary method (more reliable).
    
    Args:
        url: The URL to fetch
        timeout: Request timeout in seconds
        
    Returns:
        Text content if successful, None otherwise
    """
    # Try curl first - more reliable for this site
    try:
        import subprocess
        user_agent = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        result = subprocess.run(
            f'curl -L -A "{user_agent}" -s -m {timeout} "{url}"',
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout + 5
        )
        if result.returncode == 0 and result.stdout and len(result.stdout) > 100:
            # Check if we got a valid response (not a 403 error page)
            if '403' not in result.stdout[:500] or 'Forbidden' not in result.stdout[:500]:
                return result.stdout
            else:
                logger.debug(f"Got 403 for {url}, trying different approach")
    except Exception as e:
        logger.debug(f"Curl failed for {url}: {e}")
    
    # Try with requests library using different headers
    try:
        # Use a different set of headers
        headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
            'Cache-Control': 'no-cache',
        }
        response = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        if response.status_code == 200 and len(response.text) > 100:
            return response.text
    except Exception as e:
        logger.debug(f"Requests also failed for {url}: {e}")
    
    # Last resort - try with different curl approach
    try:
        import subprocess
        result = subprocess.run(
            f'curl -L -H "User-Agent: Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1" -s -m {timeout} "{url}"',
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout + 5
        )
        if result.returncode == 0 and result.stdout and len(result.stdout) > 100:
            return result.stdout
    except Exception as e:
        logger.debug(f"Fallback curl also failed for {url}: {e}")
    
    logger.error(f"All methods failed for {url}")
    return None


def parse_sitemap(xml_content: str) -> List[str]:
    """
    Parse sitemap XML and extract all blog URLs.
    
    Args:
        xml_content: Raw XML content from sitemap
        
    Returns:
        List of unique blog URLs
    """
    try:
        # Parse XML
        root = ET.fromstring(xml_content)
        
        # Find all URL elements - handle namespaces
        # The sitemap uses the default namespace http://www.sitemaps.org/schemas/sitemap/0.9
        urls = []
        
        # Try with namespace
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        for url_elem in root.findall('.//sm:loc', ns):
            if url_elem.text:
                urls.append(url_elem.text)
        
        # Try without namespace (some elements might not use it)
        if not urls:
            for url_elem in root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc'):
                if url_elem.text:
                    urls.append(url_elem.text)
        
        # Also try finding loc elements without any namespace handling
        if not urls:
            # Use regex to extract URLs directly
            loc_matches = re.findall(r'<loc>([^<]+)</loc>', xml_content)
            urls = loc_matches
        
        # Remove duplicates while preserving order
        seen = set()
        unique_urls = []
        for url in urls:
            if url not in seen:
                seen.add(url)
                unique_urls.append(url)
        
        logger.info(f"Found {len(unique_urls)} unique blog URLs from sitemap")
        return unique_urls
        
    except ET.ParseError as e:
        logger.error(f"Error parsing sitemap XML: {e}")
        # Try regex fallback
        logger.info("Trying regex fallback for sitemap parsing")
        try:
            loc_matches = re.findall(r'<loc>([^<]+)</loc>', xml_content)
            seen = set()
            unique_urls = []
            for url in loc_matches:
                if url not in seen:
                    seen.add(url)
                    unique_urls.append(url)
            logger.info(f"Found {len(unique_urls)} URLs via regex fallback")
            return unique_urls
        except Exception as regex_error:
            logger.error(f"Regex fallback also failed: {regex_error}")
            return []


def clean_text(text: str) -> str:
    """
    Clean text by removing extra whitespace and special characters.
    
    Args:
        text: Raw text to clean
        
    Returns:
        Cleaned text
    """
    if not text:
        return ""
    
    # Remove extra whitespace
    text = re.sub(r'\s+', ' ', text)
    # Strip leading/trailing whitespace
    text = text.strip()
    
    return text


def html_to_markdown(soup: BeautifulSoup) -> str:
    """
    Convert HTML content to Markdown format.
    
    Args:
        soup: BeautifulSoup object with parsed HTML
        
    Returns:
        Markdown formatted string
    """
    markdown_parts = []
    
    # Process all elements in order
    for element in soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'ul', 'ol', 'li', 'blockquote', 'div', 'span', 'a', 'strong', 'em', 'b', 'i']):
        text = clean_text(element.get_text())
        
        if not text:
            continue
            
        # Handle headings
        if element.name in ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
            level = int(element.name[1])
            if level == 1:
                markdown_parts.append(f"# {text}\n")
            elif level == 2:
                markdown_parts.append(f"## {text}\n")
            elif level == 3:
                markdown_parts.append(f"### {text}\n")
            else:
                markdown_parts.append(f"#### {text}\n")
        
        # Handle paragraphs
        elif element.name == 'p':
            markdown_parts.append(f"{text}\n\n")
        
        # Handle list items
        elif element.name == 'li':
            # Check if parent is ordered or unordered
            parent = element.parent
            if parent is not None:
                if parent.name == 'ul':
                    markdown_parts.append(f"- {text}\n")
                elif parent.name == 'ol':
                    # Get the index from the list
                    try:
                        index = parent.find_all('li').index(element) + 1
                        markdown_parts.append(f"{index}. {text}\n")
                    except (ValueError, AttributeError):
                        markdown_parts.append(f"- {text}\n")
                else:
                    markdown_parts.append(f"- {text}\n")
            else:
                markdown_parts.append(f"- {text}\n")
        
        # Handle blockquotes
        elif element.name == 'blockquote':
            markdown_parts.append(f"> {text}\n\n")
        
        # Handle links
        elif element.name == 'a' and element.get('href'):
            href = element.get('href')
            if href.startswith('http'):
                markdown_parts.append(f"[{text}]({href})")
            else:
                markdown_parts.append(text)
        
        # Handle bold/strong
        elif element.name in ['strong', 'b']:
            markdown_parts.append(f"**{text}**")
        
        # Handle italic/em
        elif element.name in ['em', 'i']:
            markdown_parts.append(f"*{text}*")
        
        # Handle divs and spans - just get text
        elif element.name in ['div', 'span']:
            if text:
                markdown_parts.append(f"{text}\n\n")
    
    return ''.join(markdown_parts)


def extract_key_takeaways(soup: BeautifulSoup) -> List[str]:
    """
    Extract key takeaways from the page.
    
    Args:
        soup: BeautifulSoup object with parsed HTML
        
    Returns:
        List of key takeaway strings
    """
    takeaways = []
    
    # Look for common key takeaway patterns
    takeaway_patterns = [
        # Look for elements with "takeaway" in class or id
        {'class': re.compile(r'takeaway', re.I)},
        {'id': re.compile(r'takeaway', re.I)},
        # Look for specific heading patterns
        {'class': re.compile(r'key-takeaway', re.I)},
        {'id': re.compile(r'key-takeaway', re.I)},
    ]
    
    for pattern in takeaway_patterns:
        elements = soup.find_all(**pattern)
        for elem in elements:
            text = clean_text(elem.get_text())
            if text and text not in takeaways:
                takeaways.append(text)
    
    # Also look for list items in sections that might be takeaways
    # Check for common section headings that indicate takeaways
    takeaway_headings = ['key takeaways', 'main takeaways', 'takeaways', 'highlights', 'summary']
    
    for heading in takeaway_headings:
        # Find headings that match
        headings = soup.find_all(['h1', 'h2', 'h3', 'h4'], string=re.compile(heading, re.I))
        
        for heading_elem in headings:
            # Get the next sibling elements until next heading
            next_elem = heading_elem.find_next_sibling()
            while next_elem:
                if next_elem.name in ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
                    break
                if next_elem.name == 'ul' or next_elem.name == 'ol':
                    for li in next_elem.find_all('li'):
                        text = clean_text(li.get_text())
                        if text and text not in takeaways:
                            takeaways.append(text)
                elif next_elem.name == 'p':
                    text = clean_text(next_elem.get_text())
                    if text and text not in takeaways:
                        takeaways.append(text)
                next_elem = next_elem.find_next_sibling()
    
    return takeaways


def extract_author(soup: BeautifulSoup) -> Optional[str]:
    """
    Extract author name from the page.
    
    Args:
        soup: BeautifulSoup object with parsed HTML
        
    Returns:
        Author name if found, None otherwise
    """
    # Common author selectors
    author_patterns = [
        {'class': re.compile(r'author', re.I)},
        {'id': re.compile(r'author', re.I)},
        {'rel': ['author']},
        {'itemprop': 'author'},
    ]
    
    for pattern in author_patterns:
        elements = soup.find_all(**pattern)
        for elem in elements:
            text = clean_text(elem.get_text())
            if text and len(text) < 100:  # Reasonable author name length
                return text
    
    # Look for meta tags
    meta_author = soup.find('meta', {'name': 'author'})
    if meta_author and meta_author.get('content'):
        return clean_text(meta_author['content'])
    
    # Look for schema.org author
    schema_author = soup.find(itemprop='author')
    if schema_author:
        return clean_text(schema_author.get_text())
    
    return None


def extract_categories_tags(soup: BeautifulSoup) -> Tuple[Optional[str], List[str]]:
    """
    Extract category and tags from the page.
    
    Args:
        soup: BeautifulSoup object with parsed HTML
        
    Returns:
        Tuple of (category, tags_list)
    """
    categories = []
    tags = []
    
    # Look for category patterns
    category_patterns = [
        {'class': re.compile(r'category', re.I)},
        {'id': re.compile(r'category', re.I)},
        {'rel': ['category']},
    ]
    
    for pattern in category_patterns:
        elements = soup.find_all(**pattern)
        for elem in elements:
            text = clean_text(elem.get_text())
            if text and text not in categories:
                categories.append(text)
    
    # Look for tag patterns
    tag_patterns = [
        {'class': re.compile(r'tag', re.I)},
        {'id': re.compile(r'tag', re.I)},
        {'rel': ['tag']},
    ]
    
    for pattern in tag_patterns:
        elements = soup.find_all(**pattern)
        for elem in elements:
            text = clean_text(elem.get_text())
            if text and text not in tags:
                tags.append(text)
    
    # Get first category as main category
    category = categories[0] if categories else None
    
    return category, tags


def extract_title(soup: BeautifulSoup) -> Optional[str]:
    """
    Extract title from the page.
    
    Args:
        soup: BeautifulSoup object with parsed HTML
        
    Returns:
        Title if found, None otherwise
    """
    # Try og:title first
    og_title = soup.find('meta', property='og:title')
    if og_title and og_title.get('content'):
        return clean_text(og_title['content'])
    
    # Try title tag
    title_tag = soup.find('title')
    if title_tag:
        return clean_text(title_tag.get_text())
    
    # Try h1
    h1 = soup.find('h1')
    if h1:
        return clean_text(h1.get_text())
    
    # Try schema.org headline
    schema_headline = soup.find(itemprop='headline')
    if schema_headline:
        return clean_text(schema_headline.get_text())
    
    return None


def extract_article_content(soup: BeautifulSoup) -> str:
    """
    Extract the main article content from the page.
    
    Args:
        soup: BeautifulSoup object with parsed HTML
        
    Returns:
        Markdown formatted article content
    """
    # Remove unwanted elements
    unwanted_tags = ['script', 'style', 'nav', 'header', 'footer', 'aside', 
                     'form', 'iframe', 'noscript', 'button', 'input']
    
    for tag in unwanted_tags:
        for elem in soup.find_all(tag):
            elem.decompose()
    
    # Remove elements with common ad-related classes/ids
    ad_patterns = [
        re.compile(r'ad[s]?', re.I),
        re.compile(r'promo', re.I),
        re.compile(r'sponsor', re.I),
        re.compile(r'banner', re.I),
        re.compile(r'newsletter', re.I),
        re.compile(r'subscribe', re.I),
    ]
    
    for elem in soup.find_all(class_=ad_patterns):
        elem.decompose()
    
    for elem in soup.find_all(id=ad_patterns):
        elem.decompose()
    
    # Try to find main content area
    content_selectors = [
        {'class': re.compile(r'content', re.I)},
        {'id': re.compile(r'content', re.I)},
        {'class': re.compile(r'article', re.I)},
        {'id': re.compile(r'article', re.I)},
        {'class': re.compile(r'post', re.I)},
        {'id': re.compile(r'post', re.I)},
        {'itemprop': 'articleBody'},
        {'role': 'main'},
    ]
    
    content_elem = None
    for selector in content_selectors:
        content_elem = soup.find(**selector)
        if content_elem:
            break
    
    # If no specific content area found, use body
    if not content_elem:
        content_elem = soup.find('body')
    
    if content_elem:
        return html_to_markdown(content_elem)
    
    return ""


def scrape_blog(url: str) -> Optional[Dict]:
    """
    Scrape a single blog post and extract all relevant information.
    
    Args:
        url: URL of the blog post
        
    Returns:
        Dictionary with blog data or None if failed
    """
    logger.info(f"Scraping: {url}")
    
    # Use curl fallback for better success rate
    html_content = fetch_url_text(url)
    if not html_content:
        logger.warning(f"Failed to fetch: {url}")
        return None
    
    try:
        soup = BeautifulSoup(html_content, 'html.parser')
        
        # Extract all fields
        title = extract_title(soup)
        author = extract_author(soup)
        category, tags = extract_categories_tags(soup)
        takeaways = extract_key_takeaways(soup)
        content = extract_article_content(soup)
        
        blog_data = {
            'url': url,
            'title': title,
            'author': author,
            'category': category,
            'tags': tags,
            'takeaways': takeaways,
            'content': content
        }
        
        logger.info(f"Successfully scraped: {title}")
        return blog_data
        
    except Exception as e:
        logger.error(f"Error parsing {url}: {e}")
        return None


def format_blog_markdown(blog: Dict) -> str:
    """
    Format a blog dictionary as Markdown.
    
    Args:
        blog: Dictionary with blog data
        
    Returns:
        Markdown formatted string
    """
    parts = []
    
    # Title
    title = blog.get('title', 'Untitled')
    parts.append(f"# {title}\n")
    
    # Category and Author
    category = blog.get('category')
    author = blog.get('author')
    
    meta_parts = []
    if category:
        meta_parts.append(f"*{category}*")
    if author:
        meta_parts.append(f"By {author}")
    
    if meta_parts:
        parts.append(' '.join(meta_parts) + "\n")
    
    # Key Takeaways
    takeaways = blog.get('takeaways', [])
    if takeaways:
        parts.append("### Key Takeaways:\n")
        for takeaway in takeaways:
            # Clean up the takeaway text
            takeaway = clean_text(takeaway)
            if takeaway:
                parts.append(f"- {takeaway}\n")
        parts.append("\n")
    
    # Full content
    content = blog.get('content', '')
    if content:
        parts.append(content)
    
    # Add separator
    parts.append("\n---\n")
    
    return ''.join(parts)


def save_blogs(blogs: List[Dict], output_path: str) -> None:
    """
    Save all blogs to a Markdown file.
    
    Args:
        blogs: List of blog dictionaries
        output_path: Path to save the output file
    """
    logger.info(f"Saving {len(blogs)} blogs to {output_path}")
    
    with open(output_path, 'w', encoding='utf-8') as f:
        # Write header
        f.write("# Fomo.ai Blog Posts\n\n")
        f.write("This file contains all scraped blog posts from fomo.ai.\n\n")
        f.write("---\n\n")
        
        # Write each blog
        for blog in blogs:
            markdown = format_blog_markdown(blog)
            f.write(markdown)
        
        # Write total count at the end
        f.write(f"\n---\n\n")
        f.write(f"**Total number of blogs scraped: {len(blogs)}**\n")
    
    logger.info(f"Successfully saved to {output_path}")


def main():
    """
    Main function to run the web scraper.
    """
    logger.info("Starting Fomo.ai Web Scraper")
    
    # Create output directory if it doesn't exist
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_path = os.path.join(OUTPUT_DIR, OUTPUT_FILE)
    
    # Step 1: Fetch sitemap from URL
    logger.info(f"Fetching sitemap from {SITEMAP_URL}")
    sitemap_text = fetch_url_text(SITEMAP_URL)
    
    if not sitemap_text:
        logger.error("Failed to fetch sitemap from URL. Exiting.")
        return
    
    # Step 2: Parse sitemap to get blog URLs
    blog_urls = parse_sitemap(sitemap_text)
    
    if not blog_urls:
        logger.error("No blog URLs found in sitemap. Exiting.")
        return
    
    logger.info(f"Found {len(blog_urls)} unique blog URLs")
    
    # Step 3: Scrape each blog
    blogs = []
    total = len(blog_urls)
    
    for i, url in enumerate(blog_urls, 1):
        logger.info(f"Processing blog {i}/{total}: {url}")
        
        blog = scrape_blog(url)
        if blog:
            blogs.append(blog)
        
        # Add delay between requests to be respectful
        if i < total:
            time.sleep(REQUEST_DELAY)
    
    # Step 4: Save to Markdown file
    if blogs:
        save_blogs(blogs, output_path)
        logger.info(f"Successfully scraped {len(blogs)} blogs")
    else:
        logger.warning("No blogs were successfully scraped")
    
    logger.info("Web scraping complete!")


if __name__ == "__main__":
    main()
