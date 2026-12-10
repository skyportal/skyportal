import gzip
import logging
import re
import time
from io import BytesIO, StringIO
from urllib.parse import urljoin

import numexpr as ne
import numpy as np
import pandas as pd
import requests
from astropy import units as u
from astropy.coordinates import SkyCoord
from bs4 import BeautifulSoup

MOA_DEFAULT_FILTER = "R"


def jd_to_mjd(jd):
    """
    Convert Julian Date (JD) to Modified Julian Date (MJD).
    This function ONLY removes the base of 2400000.5 from the Julian Date.

    The current assumption is that the HJD reported by OGLE/KMTNET is in
    Heliocentric Julian Date (HJD) reference frame, with UTC timestamp.
    MOA uses BJD, and not correction for HJD.

    The conversion of MJD (stored in mntleaf to HJD, used in BAGLE is a simple
    subtraction of 2400000.5 from the Julian Date.

    If we find out the timestamps are other than HJD/UTC from the ground-based
    telescopes, we will need to adjust this function accordingly.

    Parameters:
    -----------
    jd : float or pd.Series
        Julian Date(s) to convert.

    Returns:
    --------
    float or pd.Series
        Modified Julian Date(s).

    Checklist:
    OGLE: get_ogle_params sends in HJD to be converted to MJD with mjd_to_jd
    KMTNET: get_kmtnet_params sends in HJD to be
    MOA
    PRIME
    """

    mjd = np.asarray(jd) - 2400000.5
    if isinstance(jd, pd.Series):
        return pd.Series(mjd, index=jd.index, name=jd.name)
    elif isinstance(jd, list):
        return mjd.tolist()
    elif np.isscalar(jd):
        return float(mjd)
    else:
        return mjd


def correct_kmtnet_t0_jd(jd_in, year):
    if int(year) < 2023:
        # KMTNET MJD zeropoint is different for years before 2023
        jd_in = jd_in + 2450000  # Add base to HJD with no offset
    else:
        # KMTNET zeropoint for t0 after 2022 is:
        jd_in = jd_in + 2400000

    jd_out = jd_to_mjd(jd_in)  # Convert to MJD by subtracting 2400000.5
    return jd_out


def correct_kmtnet_photometry_jd(jd_in, year):
    if int(year) < 2023:
        # KMTNET MJD zeropoint is different for years before 2023
        jd_out = jd_in + 2450000  # Add base to Julian date to get to HJD
    else:
        # KMTNET zeropoint for photometry after 2022 is:
        jd_out = jd_in
    jd_out = jd_to_mjd(jd_out)  # Convert to MJD by subtracting 2400000.5
    return jd_out


def correct_moa_t0_jd(jd_in):
    """
    Convert MOA Julian Date (JD) to Modified Julian Date (MJD).

    MOA uses Julian Date timestamps that need to be converted to MJD
    for consistency with other survey data in MNTLEAF.

    Parameters:
    -----------
    jd_in : float or pd.Series
        Julian Date(s) from MOA data to convert.

    Returns:
    --------
    float or pd.Series
        Modified Julian Date(s).

    Examples:
    ---------
    >>> correct_moa_t0_jd(2460000.0)
    59999.5
    """
    return jd_to_mjd(jd_in)


def get_prime_alerts(year=2025):
    """
    Fetches MOAPRIME alerts for a given year by rendering the page (without Selenium).

    Parameters:
    -----------
    year : int, optional
        The year of the alerts to fetch (default: 2024).

    Returns:
    --------
    pd.DataFrame or None
        DataFrame containing PRIME alerts with columns: Alert name, Internal ID, RA, Dec, t0, tE (days), Amax.

    Notes:
    ------
    http://www-ir.ess.sci.osaka-u.ac.jp/prime/about/telescope.html
    20°48'42",-32°23'14", elevation 1789m）
    PRIME alerts in 2024 use a webpage that is generated on the fly with JavaScript.
    This requires selenium module to mock the interaction with the browser and scrape the data.
    PRIME alerts in 2025 use a webpage that is text based so basic webscraping works fine.

    Useful link: https://moaprime.massey.ac.nz/alerts
    """

    # Step 1: Open the browser and load the page
    if str(year) == "2024":
        # Selenium has a narrow use case and is not always installed.
        from selenium import webdriver
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        url = "https://moaprime.massey.ac.nz/prime2024"
        # Configure Selenium options
        options = webdriver.ChromeOptions()
        options.add_argument("--headless")  # Run in headless mode
        options.add_argument("--disable-gpu")
        options.add_argument("--no-sandbox")
        options.add_argument("--log-level=3")

        # Launch Chrome WebDriver
        driver = webdriver.Chrome(options=options)
        driver.get(url)

        # Step 2: Wait for table rows (<tr>) to appear
        try:
            logging.debug("Waiting for table rows to load...")
            WebDriverWait(driver, 20).until(
                EC.presence_of_element_located((By.XPATH, "//tbody/tr"))
            )
            logging.debug("Table rows detected.")
        except Exception as e:
            logging.error(
                "Timeout: Table rows did not load within the wait time: %s", e
            )
            driver.quit()
            raise RuntimeError("PRIME alert table did not load.") from e

        # Step 3: Extract table headers
        header_elements = driver.find_elements(By.XPATH, "//thead/tr/th")
        headers = [header.text.strip() for header in header_elements]
        logging.debug("Extracted headers: %s", headers)

        # Step 4: Extract table rows
        rows = driver.find_elements(By.XPATH, "//tbody/tr")
        data = []

        for index, row in enumerate(rows):
            cols = row.find_elements(By.TAG_NAME, "td")
            row_data = [col.text.strip() for col in cols]
            data.append(row_data)

        # Step 5: Convert to Pandas DataFrame
        if data:
            df = pd.DataFrame(data, columns=headers)
        else:
            logging.info("❌ No data found.")

        # Close the Selenium WebDriver
        driver.quit()

        del df["Internal ID"]
        del df["t0"]
        del df["tE (days)"]
        del df["Amax"]

        # Standardize column names
        column_mapping = {"Alert name": "url_name", "RA": "RA", "Dec": "Dec"}
        df = df.rename(columns=column_mapping)
        # Construct MULab  name:
        df["alert_name"] = "PB" + str(year)[-2:] + df["url_name"].str[-3:]

        # Construct alert URLs
        # # https://moaprime.massey.ac.nz/prime2024/display/PRIME-2024-BLG-001
        base_url = "https://moaprime.massey.ac.nz/prime2024/display/PRIME-"
        full_url = base_url + str(year) + "-BLG-" + df["url_name"].str[-3:]
        df["alert_url"] = full_url

    # 2024 and 2025 use completely different websites.
    if str(year) >= "2025":
        url = "https://moaprime.massey.ac.nz/alerts/index/prime/" + str(year)
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
        }

        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError(
                f"Failed to retrieve data from {url} (Status Code: {response.status_code})"
            )

        # Parse the HTML with BeautifulSoup
        soup = BeautifulSoup(response.text, "html.parser")
        # Identifies the correct table
        table = soup.find("table", bgcolor="#FFCC99")

        if not table:
            raise ValueError("Could not find the alerts table on the webpage.")

        # Extract data from table rows
        alerts = []
        for row in table.find_all("tr")[1:]:  # Skip header row
            cols = row.find_all("td")
            if len(cols) < 4:
                continue  # Skip malformed rows

            # Extract relevant fields
            alert_name = cols[0].find("a").text.strip()
            ra = cols[2].text.strip()
            dec = cols[3].text.strip()

            alerts.append((alert_name, ra, dec))

        # Convert to DataFrame
        df = pd.DataFrame(alerts, columns=["Alert Name", "RA", "Dec"])
        # Construct MULab  name:
        df["alert_name"] = "PB" + str(year)[-2:] + df["Alert Name"].str[-4:]

    return df


def get_moa_alerts2(year):
    """
    Fetches MOA alerts for a given year and returns a DataFrame.
    """
    url = f"https://moaprime.massey.ac.nz/moaarchive/list/{year}"  # Pre-2024 JSON)
    if int(year) >= 2025:
        url = f"https://moaprime.massey.ac.nz/alerts/index/moa/{year}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
    }

    response = requests.get(url, headers=headers, timeout=15)
    response.raise_for_status()

    content_type = response.headers.get("Content-Type", "")

    if "application/json" in content_type:
        # JSON Response (2024 and earlier)
        json_data = response.json()
        headers = json_data["metadata"]
        entries = json_data["entries"]
        df = pd.DataFrame(entries, columns=headers)

    else:
        # HTML Response (2025 and later)
        soup = BeautifulSoup(response.text, "lxml")
        table = soup.find("table", bgcolor="#FFCC99")

        if not table:
            raise ValueError("Could not find the data table in the HTML response.")

        data = []
        for row in table.find_all("tr")[1:]:  # Skip header row
            cols = row.find_all("td")
            if len(cols) < 8:
                continue
            entry = {
                "alert_name": cols[0].get_text(strip=True),
                "RA": cols[2].get_text(strip=True),
                "Dec": cols[3].get_text(strip=True),
            }
            data.append(entry)

        df = pd.DataFrame(data)

    # Standardize column names
    column_mapping = {"Name": "alert_name", "RA": "RA", "Dec": "Dec"}
    df = df.rename(columns=column_mapping)

    # Construct alert URLs
    df["alert_url"] = df["alert_name"].apply(lambda name: f"{name}")
    df["alert_url"] = df["alert_url"].str.replace("MOA-", "", regex=False)

    if int(year) < 2025:
        alert_number = df["alert_url"].str[-3:]
    elif int(year) >= 2025:
        alert_number = df["alert_url"].str[-4:]

    yr_2dig = str(year)[-2:]
    df["prefix"] = np.where(
        df["alert_url"].str.contains("LMC", na=False),
        "ML",
        np.where(df["alert_url"].str.contains("BLG", na=False), "MB", ""),
    )
    df["alert_name"] = df["prefix"] + yr_2dig + alert_number
    # Merge extracted parameters
    df = df.drop(columns=["alert_url"], errors="ignore")

    return df


def get_moa_params(alert_url, *, session=None):
    """
    Scrape additional parameters for an individual MOA alert.

    Parameters:
    -----------
    alert_url : str
        The relative URL of the alert page, e.g. "2025-BLG-0015".

    Returns:
    --------
    pd.DataFrame

    Example:
    --------
    df = update_mntleaf.get_moa_params("2025-BLG-0015")
    """
    year = alert_url[2:4]
    if int(year) < 25:
        alert_number = alert_url[-3:]
    else:
        alert_number = alert_url[-4:]
    logging.debug("\n ALERT URL: %s", alert_url)
    if "BLG" in alert_url:
        alert_prefix = "MB"
    elif "LMC" in alert_url:
        alert_prefix = "ML"
    else:
        logging.error("Unknown MOA alert type in URL: %s", alert_url)
    alert_name = alert_prefix + year + alert_number
    logging.debug(
        "get_moa_params,alert_name, alert_url: %s , %s ", alert_name, alert_url
    )

    if int(year) < 25:
        base_url = f"https://moaprime.massey.ac.nz/moaarchive/event/{alert_url}"
    else:
        base_url = f"https://moaprime.massey.ac.nz/alerts/display/MOA-{alert_url}"
    logging.debug("Alert URL: %s ", base_url)
    try:
        client = session or requests
        response = client.get(
            base_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")

        # Initialize extracted values
        t0, t0_err, tE, tE_err, u0, u0_err, Ibase, Ibase_err = [np.nan] * 8
        discovery_date, internal_id = None, None

        # Extract Internal ID and Discovery Date
        metadata_table = soup.find("div", id="metadata").find("table")
        rows = metadata_table.find_all("tr")
        for row in rows:
            cols = row.find_all("td")
            if len(cols) < 2:
                continue
            label, value = cols[0].text.strip(), cols[1].text.strip()
            if "Internal ID" in label:
                internal_id = value
            elif "Discovery Date" in label:
                discovery_date = value

        # Extract Microlensing Parameters from PSSL section
        micro_table = soup.find("div", id="micro").find("table")
        rows = micro_table.find_all("tr")

        for row in rows:
            cols = row.find_all("td")
            if len(cols) < 5:
                continue
            key = cols[0].text.strip()

            if key.startswith("tmax"):
                # Extract only the numeric part of the string
                t0_value = re.search(r"([\d.]+)", cols[2].text)
                t0_err_value = re.search(r"([\d.]+)", cols[4].text)
                if t0_value:
                    t0 = correct_moa_t0_jd(float(t0_value.group(1)))
                if t0_err_value:
                    t0_err = float(t0_err_value.group(1))
            elif key.startswith("tE"):
                tE_value = re.search(r"([\d.]+)", cols[2].text)
                tE_err_value = re.search(r"([\d.]+)", cols[4].text)
                if tE_value:
                    tE = float(tE_value.group(1))
                if tE_err_value:
                    tE_err = float(tE_err_value.group(1))
            elif key.startswith("u0"):
                u0_value = re.search(r"([\d.]+)", cols[2].text)
                u0_err_value = re.search(r"([\d.]+)", cols[4].text)
                if u0_value:
                    u0 = float(u0_value.group(1))
                if u0_err_value:
                    u0_err = float(u0_err_value.group(1))
            elif key.startswith("Ibase"):
                Ibase_value = re.search(r"([\d.]+)", cols[2].text)
                Ibase_err_value = re.search(r"([\d.]+)", cols[4].text)
                if Ibase_value:
                    Ibase = float(Ibase_value.group(1))
                if Ibase_err_value:
                    Ibase_err = float(Ibase_err_value.group(1))

        data = {
            "alert_name": alert_name,
            "alert_url": base_url,
            "t0": t0,
            "t0_err": t0_err,
            "tE": tE,
            "tE_err": tE_err,
            # "Amax": None,
            # "Amax_err": None,
            "u0": u0,
            "u0_err": u0_err,
            "Ibase": Ibase,
            "Ibase_err": Ibase_err,
        }

        return pd.DataFrame([data])

    except Exception as e:
        logging.error(f"Error retrieving {alert_url}: {e}")
        # Return NaN for missing values
        return None


def get_moa_params_summary(year, *, session=None):
    """
    Scrape the Summary page for MOA to retrieve parameters for all alerts in a given year.
    Parameters:
    year : int
        The year of the alerts to fetch (e.g., 2024, 2025).
    Returns:
    pd.DataFrame
        DataFrame with columns: alert_name, datetime, ra, dec, peak_date, baseline, amplitude, mag
    """
    if year >= 2025:
        url = f"https://moaprime.massey.ac.nz/alerts/index/moa/{year}"
    else:
        raise ValueError("Only years 2025 and later are supported for HTML scraping.")

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
    }

    client = session or requests
    response = client.get(url, headers=headers, timeout=15)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "lxml")
    table = soup.find("table")

    if not table:
        raise ValueError("Could not find the data table in the HTML response.")

    data = []
    for row in table.find_all("tr")[1:]:  # Skip header row
        cols = row.find_all("td")
        if len(cols) != 8:
            continue
        entry = {
            "alert_name": cols[0].get_text(strip=True),
            "datetime": cols[1].get_text(strip=True),
            "ra": cols[2].get_text(strip=True),
            "dec": cols[3].get_text(strip=True),
            "peak_date": cols[4].get_text(strip=True),
            "baseline": float(cols[5].get_text(strip=True))
            if cols[5].get_text(strip=True)
            else np.nan,
            "Amax": float(cols[6].get_text(strip=True))
            if cols[6].get_text(strip=True)
            else np.nan,
            "I0": float(cols[7].get_text(strip=True))
            if cols[7].get_text(strip=True)
            else np.nan,
        }
        data.append(entry)

    df = pd.DataFrame(data)

    def format_moa_obj_id(alert_name):
        """
        Reformat the alert name to our naming convention, into a column called obj_id
        Input alert name: MOA-2025-BLG-0330
        Output obj_id: MB250330
        """
        parts = alert_name.split("-")
        if len(parts) < 4:
            return None
        origin, year_full, event_type, number = parts[0], parts[1], parts[2], parts[3]
        year = year_full[-2:]  # Last two digits
        if event_type == "BLG":
            prefix = "MB"
        elif event_type == "LMC":
            prefix = "ML"
        else:
            prefix = "M?"  # Fallback
        return f"{prefix}{year}{number}"

    df["obj_id"] = df["alert_name"].apply(format_moa_obj_id)
    df = df.drop(columns=["alert_name", "datetime", "ra", "dec", "peak_date"])
    df = df.rename(columns={"I0": "Isrc"})  #  "I0" is equivalent to 'Isrc'.
    return df


def get_prime_params(alert_url):
    """
    Scrape additional parameters for an individual MOA-PRIME alert.

    Parameters:
    -----------
    alert_url : str
        The relative URL of the alert page, e.g. "PRIME-2025-BLG-0001".

    Returns:
    --------
    list
        A list of extracted parameters: [alert_name, alert_url, t0, t0_err, tE, tE_err, u0, u0_err, Hbase, Hbase_err].
    """
    year = alert_url[8:10]
    if int(year) < 25:
        alert_number = alert_url[-3:]
    elif int(year) >= 25:
        alert_number = alert_url[-4:]
    if "PRIME" in alert_url:
        alert_prefix = "PB"
    else:
        logging.error("Unknown PRIME alert type in URL: %s", alert_url)
    alert_name = alert_prefix + year + alert_number
    logging.debug(
        "get_prime_params,alert_name, alert_url: %s , %s ", alert_name, alert_url
    )

    if int(year) < 25:
        # ex: https://moaprime.massey.ac.nz/prime2024/display/PRIME-2024-BLG-275
        base_url = f"https://moaprime.massey.ac.nz/prime2024/display/{alert_url}"
    elif int(year) >= 25:
        # ex: https://moaprime.massey.ac.nz/alerts/display/PRIME-2025-BLG-0001
        base_url = f"https://moaprime.massey.ac.nz/alerts/display/{alert_url}"
    logging.debug("Alert URL: %s ", base_url)
    try:
        response = requests.get(
            base_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")

        # Initialize extracted values
        t0, t0_err, tE, tE_err, u0, u0_err, Hbase, Hbase_err = [np.nan] * 8
        discovery_date, internal_id = None, None

        # Extract Internal ID and Discovery Date
        metadata_table = soup.find("div", id="metadata").find("table")
        rows = metadata_table.find_all("tr")
        for row in rows:
            cols = row.find_all("td")
            if len(cols) < 2:
                continue
            label, value = cols[0].text.strip(), cols[1].text.strip()
            if "Internal ID" in label:
                internal_id = value
            elif "Discovery Date" in label:
                discovery_date = value

        # Extract Microlensing Parameters from PSSL section
        micro_table = soup.find("div", id="micro").find("table")
        rows = micro_table.find_all("tr")

        for row in rows:
            cols = row.find_all("td")
            if len(cols) < 5:
                continue
            key = cols[0].text.strip()

            if key.startswith("tmax"):
                # Extract only the numeric part of the string
                t0_value = re.search(r"([\d.]+)", cols[2].text)
                t0_err_value = re.search(r"([\d.]+)", cols[4].text)
                if t0_value:
                    t0 = correct_moa_t0_jd(float(t0_value.group(1)))
                if t0_err_value:
                    t0_err = float(t0_err_value.group(1))
            elif key.startswith("tE"):
                tE_value = re.search(r"([\d.]+)", cols[2].text)
                tE_err_value = re.search(r"([\d.]+)", cols[4].text)
                if tE_value:
                    tE = float(tE_value.group(1))
                if tE_err_value:
                    tE_err = float(tE_err_value.group(1))
            elif key.startswith("u0"):
                u0_value = re.search(r"([\d.]+)", cols[2].text)
                u0_err_value = re.search(r"([\d.]+)", cols[4].text)
                if u0_value:
                    u0 = float(u0_value.group(1))
                if u0_err_value:
                    u0_err = float(u0_err_value.group(1))
            elif key.startswith("Hbase"):
                Hbase_value = re.search(r"([\d.]+)", cols[2].text)
                Hbase_err_value = re.search(r"([\d.]+)", cols[4].text)
                if Hbase_value:
                    Hbase = float(Hbase_value.group(1))
                if Hbase_err_value:
                    Hbase_err = float(Hbase_err_value.group(1))

        return [
            alert_name,
            base_url,
            t0,
            t0_err,
            tE,
            tE_err,
            u0,
            u0_err,
            Hbase,
            Hbase_err,
        ]

    except Exception as e:
        logging.error(f"Error retrieving {alert_url}: {e}")
        return [alert_url, None, None] + [np.nan] * 8


def get_prime_params_summary(year):
    """
    Scrape the Summary page for PRIME to retrieve parameters for all alerts in a given year.
    Parameters:
    year : int
        The year of the alerts to fetch (e.g., 2024, 2025).
    Returns:
    pd.DataFrame
        DataFrame with columns: alert_name, datetime, ra, dec, peak_date, baseline, amplitude, Hmag
    """
    if year >= 2025:
        url = f"https://moaprime.massey.ac.nz/alerts/index/prime/{year}"
    elif year == 2024:
        url = f"https://moaprime.massey.ac.nz/prime2024"
        # not currenly working because the page is dynamically generated.
        # If the lightcurves are calibrated, then having all of the values may be useful.
        raise ValueError(
            "PRIME: Year 2024 page is dynamically generated and not supported for scraping."
        )
    else:
        raise ValueError(
            "PRIME: Only years 2025 and later are supported for HTML scraping."
        )

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
    }

    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "lxml")
    table = soup.find("table")

    if not table:
        raise ValueError("Could not find the data table in the HTML response.")

    data = []
    for row in table.find_all("tr")[1:]:  # Skip header row
        cols = row.find_all("td")
        if len(cols) != 8:
            continue
        entry = {
            "alert_name": cols[0].get_text(strip=True),
            "datetime": cols[1].get_text(strip=True),
            "ra": cols[2].get_text(strip=True),
            "dec": cols[3].get_text(strip=True),
            "peak_date": cols[4].get_text(strip=True),
            "baseline": float(cols[5].get_text(strip=True))
            if cols[5].get_text(strip=True)
            else np.nan,
            "Amax": float(cols[6].get_text(strip=True))
            if cols[6].get_text(strip=True)
            else np.nan,
            "H0": float(cols[7].get_text(strip=True))
            if cols[7].get_text(strip=True)
            else np.nan,
        }
        data.append(entry)

    df = pd.DataFrame(data)

    def format_prime_obj_id(alert_name):
        """
        Reformat the alert name to our naming convention, into a column called obj_id
        Input alert name: PRIME-2025-BLG-0330
        Output obj_id: PB250330
        """
        parts = alert_name.split("-")
        if len(parts) < 4:
            return None
        origin, year_full, event_type, number = parts[0], parts[1], parts[2], parts[3]
        year = year_full[-2:]  # Last two digits
        prefix = "PB"
        return f"{prefix}{year}{number}"

    df["obj_id"] = df["alert_name"].apply(format_prime_obj_id)
    df = df.drop(columns=["alert_name", "datetime", "ra", "dec", "peak_date"])
    df = df.rename(columns={"H0": "Hsrc"})  #  "I0" is equivalent to 'Isrc'.
    return df


def get_ogle_params(source, *, etag=None, session=None):
    """
    Get all the different OGLE alert parameters (along with their uncertainties)
    from the individual web pages. The uncertainties are not listed on the
    front summary page or lenses.par file in the data download unfortunately.

    The "_e" values are the uncertainties.
    Returns None when a conditional request finds the page unchanged.
    """

    # Add a column for the alert name (of the form OBYYNNNN, YY=year, NNN=alert number)
    # use OB for BLG, OD for DG, and OG for GD
    year = "20" + str(source[2:4])
    pref = source[1]  # 'B', 'D', or 'G'
    prefix_map = {"B": "blg", "D": "dg", "G": "gd"}
    try:
        prefix = prefix_map[pref.upper()]
    except KeyError:
        raise ValueError(f"Invalid prefix: {pref}")

    logging.debug("prefix: %s", prefix)

    if year in [
        "2011",
        "2012",
        "2013",
        "2014",
        "2015",
        "2016",
        "2017",
        "2018",
        "2019",
        "2022",
        "2023",
        "2024",
        "2025",
        "2026",
    ]:
        # alert_name = 'O' + pref + year[2:] + source[4:8].zfill(4)
        url1 = "https://ogle.astrouw.edu.pl/ogle4/ews/" + year + "/"
        #       https://ogle.astrouw.edu.pl/ogle4/ews/2025/ews.html
        url2 = prefix + "-" + source[4:8].zfill(4) + ".html"
        # url2 = alert_url + '.html'
        # https://ogle.astrouw.edu.pl/ogle4/ews/2014/blg-0001.html
        #        /ogle/ogle4/ews/2015/blg-0001.html
        logging.debug("Later years: 2011-2025")
    elif year in [
        "2002",
        "2003",
        "2004",
        "2005",
        "2006",
        "2007",
        "2008",
        "2009",
        "2010",
    ]:
        # alert_name = 'O' + pref + year[2:] + source[5:8].zfill(4)
        url1 = "https://ogle.astrouw.edu.pl/ogle3/ews/" + year + "/"
        url2 = prefix + "-" + source[5:8].zfill(3) + ".html"
        # url2 = alert_url + '.html'
        logging.debug("Earlier years: 2000-2009")
    else:
        logging.info(" GET_OGLE_PARAMS: Invalid year for OGLE alerts: %s", str(year))
        return None

    url = url1 + url2
    logging.debug(f"\nGET_OGLE_PARAMS for source: {source} from: {url}\n")
    client = session or requests
    headers = {"If-None-Match": etag} if etag else None
    response = client.get(url, headers=headers, timeout=15)
    if response.status_code == 304:
        return None
    response.raise_for_status()
    html = response.content

    soup = BeautifulSoup(html, "html.parser")
    header_list = soup.find_all("table")[1].find("td").text.split()
    param_list = soup.find_all("table")[2].find("td").text.split()

    # Parse the scraped data.
    RA = header_list[7]
    Dec = header_list[10]
    c = SkyCoord(ra=RA, dec=Dec, unit=(u.hourangle, u.deg), frame="icrs")
    logging.debug("get_ogle_params param_list: %s", param_list)
    Tmax = ogle_str_to_float(param_list, 1)
    Tmax_e = ogle_str_to_float(param_list, 3)
    tau = ogle_str_to_float(param_list, 7)
    tau_e = ogle_str_to_float(param_list, 9)
    Umin = ogle_str_to_float(param_list, 11)
    Umin_e = ogle_str_to_float(param_list, 13)
    Amax = ogle_str_to_float(param_list, 15)  # Amax is not on the
    Amax_e = ogle_str_to_float(param_list, 17)
    fbl = ogle_str_to_float(param_list, 23)  # Equivalent to srcfrac in mntleaf
    fbl_e = ogle_str_to_float(param_list, 25)
    Ibl = ogle_str_to_float(param_list, 27)  # baseline in mntleaf
    Ibl_e = ogle_str_to_float(param_list, 29)
    I0 = ogle_str_to_float(param_list, 31)  # Isrc in mntleaf
    I0_e = ogle_str_to_float(param_list, 33)
    logging.debug(
        "Check source=%s Tmax=%s Tmax_e=%s tau=%s tau_e=%s Ibl=%s Ibl_e=%s I0=%s I0_e=%s url=%s",
        source,
        Tmax,
        Tmax_e,
        tau,
        tau_e,
        Ibl,
        Ibl_e,
        I0,
        I0_e,
        url,
    )
    df = pd.DataFrame(
        [
            [
                source,
                RA,
                Dec,
                Tmax,
                Tmax_e,
                tau,
                tau_e,
                Umin,
                Umin_e,
                Amax,
                Amax_e,
                fbl,
                fbl_e,
                Ibl,
                Ibl_e,
                I0,
                I0_e,
                url,
            ]
        ],
        columns=[
            "alert_name",
            "RA",
            "Dec",
            "Tmax",
            "Tmax_e",
            "tau",
            "tau_e",
            "Umin",
            "Umin_e",
            "Amax",
            "Amax_e",
            "fbl",
            "fbl_e",
            "Ibl",
            "Ibl_e",
            "I0",
            "I0_e",
            "url",
        ],
    )
    column_mapping = {
        "Tmax": "t0",
        "Tmax_e": "t0_err",
        "Umin": "u0",
        "Umin_e": "u0_err",
        "Amax": "Amax",
        "Amax_e": "Amax_err",
        "tau": "tE",
        "tau_e": "tE_err",
        "Ibl": "Ibase",
        "Ibl_e": "Ibase_err",
        "I0": "Isrc",
        "I0_e": "Isrc_err",
        "fbl": "srcfrac",
        "fbl_e": "srcfrac_err",
        "url": "alert_url",
    }
    df = df.fillna(0)
    df.rename(columns=column_mapping, inplace=True)
    df["related_event"] = None
    df.attrs["ogle_etag"] = response.headers.get("ETag")

    # Convert t0 to MJD in a robust way
    if df["t0"].dtype == "O":
        df["t0"] = jd_to_mjd(df["t0"].astype(str).str.replace("JD", "").astype(float))
    else:
        df["t0"] = jd_to_mjd(df["t0"].astype(float))
    return df


def ogle_str_to_float(list_in, idx):
    """
    Little helper function to turn strings into floats.
    """
    try:
        return float(ne.evaluate(list_in[idx]))
    except:
        return np.nan


def moa_str_to_float(value):
    """Convert extracted string values to float, handling exceptions."""
    try:
        return float(value)
    except ValueError:
        logging.warning(f"Could not convert value to float: {value}")
        return None


def _parse_ogle_alerts_html(html, year):
    """Extract source IDs and coordinates from an OGLE EWS listing."""
    soup = BeautifulSoup(html, "html.parser")
    event_pattern = re.compile(r"^(\d{4})-(BLG|DG|GD)-(\d{3,4})$")
    prefixes = {"BLG": "OB", "DG": "OD", "GD": "OG"}
    alerts = {}

    for row in soup.find_all("tr"):
        cells = row.find_all("td")
        for index, cell in enumerate(cells):
            matches = [
                match
                for link in cell.find_all("a", recursive=False)
                if (match := event_pattern.fullmatch(link.get_text(strip=True)))
                and int(match.group(1)) == year
            ]
            if not matches:
                continue
            match = matches[0]
            if len(cells) <= index + 4:
                raise ValueError(f"Missing coordinates for OGLE alert {match.group(0)}")
            ra = (cells[index + 3].find(string=True, recursive=False) or "").strip()
            dec = (cells[index + 4].find(string=True, recursive=False) or "").strip()
            try:
                SkyCoord(ra=ra, dec=dec, unit=(u.hourangle, u.deg), frame="icrs")
            except (ValueError, TypeError) as error:
                raise ValueError(
                    f"Invalid coordinates for OGLE alert {match.group(0)}"
                ) from error
            alert_name = f"{prefixes[match.group(2)]}{year % 100:02d}{match.group(3)}"
            if alert_name in alerts:
                raise ValueError(f"Duplicate OGLE alert {alert_name} in listing")
            alerts[alert_name] = {"alert_name": alert_name, "RA": ra, "Dec": dec}

    if not alerts:
        raise ValueError(f"No {year} OGLE alerts found in listing")
    linked_alerts = [
        link
        for link in soup.find_all("a")
        if (match := event_pattern.fullmatch(link.get_text(strip=True)))
        and int(match.group(1)) == year
    ]
    if len(alerts) != len(linked_alerts):
        raise ValueError(
            f"Parsed {len(alerts)} of {len(linked_alerts)} {year} OGLE alert links"
        )
    return (
        pd.DataFrame(alerts.values()).sort_values("alert_name").reset_index(drop=True)
    )


def get_ogle_alerts(year):
    """Fetch source IDs and coordinates from one OGLE EWS listing page."""
    year = int(year)
    if year in range(2011, 2020) or year in range(2022, 2026):
        url = f"https://ogle.astrouw.edu.pl/ogle4/ews/{year}/ews.html"
    elif year in range(2002, 2010):
        url = f"https://ogle.astrouw.edu.pl/ogle3/ews/{year}/ews.html"
    elif year == 2026:
        url = "https://ogle.astrouw.edu.pl/ogle4/ews/ews.html"
    else:
        raise ValueError(f"No OGLE EWS listing configured for {year}")

    logging.info("Fetching OGLE %s source listing: %s", year, url)
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    alerts = _parse_ogle_alerts_html(response.content, year)
    logging.info("Found %d OGLE %s alerts from one listing request", len(alerts), year)
    return alerts


def get_kmtnet_alerts(year):
    """
    Fetch KMTNet alert names, coordinates, and URLs from the public table.

    Parameters
    ----------
    year : int
        Year of the KMTNet alerts to fetch.

    Outputs
    -------
    DataFrame with alert_name, RA, Dec, and alert_url columns.
    """
    # Go to the KMTNet alerts site and scrape the page.
    year = str(year)  # YEAR IS NOW A STRING
    url = "https://kmtnet.kasi.re.kr/~ulens/event/" + str(year) + "/"
    logging.debug("Attempting URL: %s", url)

    response = requests.get(url, timeout=15)
    try:
        response.raise_for_status()
        html = response.content
    finally:
        response.close()

    _t0 = time.time()
    df = _parse_kmtnet_alerts_html(html, year, url)
    _t1 = time.time()

    logging.info(
        "Read %d KMTNet alerts in %.2f seconds", len(df["alert_name"]), _t1 - _t0
    )
    return df


def _parse_kmtnet_alerts_html(html, year, url):
    soup = BeautifulSoup(html, "html.parser")
    table = None
    for candidate in soup.find_all("table"):
        header = candidate.find("tr")
        if header and {"Event", "RA", "Dec"}.issubset(
            {cell.get_text(strip=True) for cell in header.find_all(["td", "th"])}
        ):
            table = candidate
            break
    if table is None:
        raise ValueError("KMTNet alerts table is missing Event, RA, or Dec headers")

    rows = table.find_all("tr")
    headers = [cell.get_text(strip=True) for cell in rows[0].find_all(["td", "th"])]
    event_col, ra_col, dec_col = (
        headers.index(name) for name in ("Event", "RA", "Dec")
    )
    alerts = []
    seen = set()
    for row in rows[1:]:
        cells = row.find_all(["td", "th"])
        if not cells:
            continue
        if len(cells) != len(headers):
            raise ValueError(
                "KMTNet alerts table has a row with the wrong number of columns"
            )
        event = cells[event_col].get_text(strip=True)
        match = re.fullmatch(rf"KMT-{year}-BLG-(\d{{4}})", event)
        if match is None or event in seen:
            raise ValueError(f"Unexpected or duplicate KMTNet event: {event}")
        seen.add(event)
        ra = cells[ra_col].get_text(strip=True)
        dec = cells[dec_col].get_text(strip=True)
        if not re.fullmatch(r"\d{1,2}:\d{2}:\d{2}(?:\.\d+)?", ra) or not re.fullmatch(
            r"[+-]\d{1,2}:\d{2}:\d{2}(?:\.\d+)?", dec
        ):
            raise ValueError(f"Invalid KMTNet coordinates for {event}: {ra}, {dec}")
        SkyCoord(ra=ra, dec=dec, unit=(u.hourangle, u.deg), frame="icrs")
        link = cells[event_col].find("a", href=True)
        if link is None:
            raise ValueError(f"Missing KMTNet alert URL for {event}")
        alerts.append(
            (f"KB{str(year)[2:]}{match.group(1)}", ra, dec, urljoin(url, link["href"]))
        )
    if not alerts:
        raise ValueError("KMTNet alerts table has no events")
    return pd.DataFrame(alerts, columns=["alert_name", "RA", "Dec", "alert_url"])


def kmtnet_str_to_float(item):
    """Convert extracted string values to float, handling exceptions."""
    try:
        return float(item.get_text().replace("\xa0", ""))
    except ValueError:
        return np.nan


def get_kmtnet_params_table(year):
    """Download and parse one year's KMTNet fit table once per update run."""
    year = str(year)
    url = f"https://kmtnet.kasi.re.kr/~ulens/event/{year}/listpage.dat"
    response = requests.get(url, timeout=15)
    try:
        response.raise_for_status()
        data = response.text.strip().split("\n")
    finally:
        response.close()
    if not data or not data[0].strip():
        raise ValueError(f"KMTNet fit table is empty: {url}")

    # 2017, 2020, 2025, and 2026 use a combined Field.StarID token.
    if year in ["2026", "2025", "2020", "2017"]:
        col_names = [
            "Event",
            "Field",
            "junk1",
            "RA",
            "Dec",
            "t0",
            "tE",
            "u0",
            "Isource",
            "Ibase",
            "Icat",
            "Ctype",
            "A_I",
            "Related event",
            "Related event2",
            "Related event3",
        ]
        columns_to_remove = [
            "Field",
            "junk1",
            "Icat",
            "Ctype",
            "Related event",
            "Related event2",
            "Related event3",
        ]
    else:
        col_names = [
            "Event",
            "Field",
            "junk1",
            "junk2",
            "RA",
            "Dec",
            "t0",
            "tE",
            "u0",
            "Isource",
            "Ibase",
            "Icat",
            "Ctype",
            "A_I",
            "Related event",
            "Related event2",
            "Related event3",
        ]
        columns_to_remove = [
            "Field",
            "junk1",
            "junk2",
            "Icat",
            "Ctype",
            "Related event",
            "Related event2",
            "Related event3",
        ]

    ncols = len(col_names)
    rows = [(line.split() + [None] * ncols)[:ncols] for line in data]
    df = pd.DataFrame(rows, columns=col_names)
    df.drop(columns=columns_to_remove, inplace=True)
    df["Isource_clean"] = pd.to_numeric(df["Isource"], errors="coerce")
    df["Ibase_clean"] = pd.to_numeric(df["Ibase"], errors="coerce")
    df["srcfrac"] = df["Isource_clean"].values.astype(float) / df[
        "Ibase_clean"
    ].values.astype(float)
    numeric_cols = ["t0", "tE", "u0", "Isource", "Ibase", "A_I"]
    df[numeric_cols] = df[numeric_cols].apply(pd.to_numeric, errors="coerce")
    df[["t0_err", "tE_err", "u0_err", "Ibase_err", "srcfrac_err", "Isrc_err"]] = 0.0
    df.rename(columns={"A_I": "Amax", "Isource": "Isrc"}, inplace=True)
    return df


def get_kmtnet_params(source, *, table=None):
    """
    Queries the KMTNet alert website and extracts fit parameters for a single source.

    Parameters:
    -----------
    source : str
        Source name in MULab format, e.g., "KB250001".

    Returns:
    --------
    pd.DataFrame
        A DataFrame containing extracted event parameters with the following columns:
        - Event: Microlensing event ID
        - Field: Observation field
        - Star ID: Unique star identifier
        - Classification: Observing program or classification
        - RA: Right Ascension (hh:mm:ss.ss)
        - Dec: Declination (dd:mm:ss.ss)
        - t_0: Time of maximum magnification (Julian Date)
        - t_E: Einstein radius crossing time (days)
        - u_0: Impact parameter (dimensionless)
        - Isource: Source I-band magnitude
        - Ibase: Baseline I-band magnitude
        - Icat: Catalog I-band magnitude
        - Ctype: Classification type or fit quality
        - A_I: Extinction in the I-band
        - Related event: Related event identifier (e.g., OGLE/MOA)
    """

    year = "20" + source[2:4]
    if table is None:
        table = get_kmtnet_params_table(year)
    alert_name = "KMT-" + year + "-BLG-" + source[-4:]
    df = table[table["Event"] == alert_name].copy()
    df["alert_url"] = (
        f"https://kmtnet.kasi.re.kr/~ulens/event/{year}/view.php?event={alert_name}"
    )

    # Prior to 2023, the timestamp on t0 is in HJD, but has one offset.
    # Different offset for 2023+
    df_t0 = correct_kmtnet_t0_jd(df["t0"], year)
    df["t0"] = df_t0
    return df


def get_moa_lightcurve(source, *, session=None):
    """
    Function that grabs MOA light curves from the alert pages.

    This function extracts the photometry data file, unzips it, and
    loads it into a pandas DataFrame.

    Updated in Feb 2025 for the new MOA website.

    Look at MAD script called sky_query_alerts.py for original code.

    Parameters
    ----------
    source : str
        The MOA alert name, e.g., "MB24002".

    Returns
    -------
    pd.DataFrame
        A DataFrame with columns: mjd, mag, magerr, alert_name, telescope.
    """

    # Convert the source name to match the MOA alert naming convention
    year = "20" + source[2:4]  # Extract year from "MBYYNNN"
    if source.startswith("MB"):
        alert_name = source.replace("MB", "MOA-")  # Convert to "MOA-YYYY-BLG-NNN"
        area = "-BLG-"
    elif source.startswith("ML"):
        alert_name = source.replace("ML", "MOA-")  # Convert to "MOA-YYYY-BLG-NNN"
        area = "-LMC-"
    alert_name = source
    alert_name_url = year + area + source[4:]

    #   UPDATE FOR 2025:
    # Pre-2024 JSON
    # url = f"https://moaprime.massey.ac.nz/moaarchive/list/{year}"
    if int(year) < 2025:
        # Construct the main event page URL
        base_url = "https://moaprime.massey.ac.nz/moaarchive/event/"
        base_url_photometry = base_url  # Same as base_url for < 2025.
        event_url = base_url + alert_name_url

    if int(year) >= 2025:
        # 2025 HTML
        # url = f"https://moaprime.massey.ac.nz/alerts/index/moa/{year}"
        base_url = f"https://moaprime.massey.ac.nz/alerts/display/MOA-"
        event_url = base_url + alert_name_url
        base_url_photometry = f"https://moaprime.massey.ac.nz"

    session = session or requests.Session()
    logging.info("get_moa_lightcurve: event url: %s", event_url)
    response = None
    try:
        response = session.get(
            event_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")

    except requests.exceptions.HTTPError as http_err:
        if response.status_code == 404:
            logging.info(f"Error 404: The requested URL was not found: {event_url}")
            return None
        else:
            logging.info(f"HTTP error occurred: {http_err}")
            return None
    except Exception as err:
        logging.error(f"An error occurred: {err}")
        return None
    finally:
        if response is not None:
            response.close()

    # Locate the photometry download link
    photometry_link = None
    for link in soup.find_all("a", href=True):
        if "phot" in link["href"]:  # Looks for photometry file link
            photometry_link = link["href"]
            break

    if not photometry_link:
        logging.info(f"No photometry website file found for {alert_name}")
        return None
    logging.debug("\n Photometry link: %s\n", photometry_link)

    filter_match = re.search(
        r"(?:MOA2|[-_/])([RV])(?=[-_/])", photometry_link, flags=re.IGNORECASE
    )
    if filter_match:
        filter_band = filter_match.group(1).upper()
    else:
        filter_band = MOA_DEFAULT_FILTER
        logging.warning(
            "Could not determine MOA filter from photometry link '%s'; defaulting to %s",
            photometry_link,
            filter_band,
        )
    logging.debug(
        "MOA photometry link %s parsed as filter_band=%s", photometry_link, filter_band
    )

    # Construct the full download URL
    photometry_url = base_url_photometry + photometry_link

    # NOTE 2025 DATA IS NOT GZIPPED, IT NEEDS A TOTALLY DIFFERENT APPROACH.
    if not photometry_link:
        logging.info(f"No photometry file found for {source}")
        return None

    photometry_url = base_url_photometry + photometry_link

    if int(year) < 2025:
        try:
            response = session.get(
                photometry_url,
                stream=True,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=30,
            )
            response.raise_for_status()
            with gzip.GzipFile(fileobj=BytesIO(response.content), mode="rb") as f_in:
                df = pd.read_csv(f_in, sep=r"\s+", comment="#", header=None)
                logging.debug("Raw number of columns for <2025: %d", df.shape[1])
                if df.shape[1] < 3:
                    logging.error(
                        f"Insufficient columns in photometry file for {source}: {df.shape[1]}"
                    )
                    return None
                # Take the first 3 columns for JD, delta_flux, flux_err
                df = df.iloc[:, :3]
                df.columns = ["JD", "delta_flux", "flux_err"]
            df_mjd = jd_to_mjd(df["JD"])  # perform time changes all in one place.
            df["mjd"] = df_mjd
            df = df[df["mjd"] > 0]
            df.drop(columns=["JD"], inplace=True)
            logging.debug("Processed df.head for <2025: %s", df.head())
        except Exception as err:
            logging.error(
                f"Error processing photometry file for data before 2025 {source}: {err}"
            )
            return None
    else:
        try:
            response = session.get(
                photometry_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30
            )
            response.raise_for_status()
            data = response.text.splitlines()
            df = pd.read_csv(
                StringIO("\n".join(data)),
                sep=r"\s+",
                comment="#",
                header=None,
                names=[
                    "JD",
                    "delta_flux",
                    "flux_err",
                    "chip",
                    "seqno",
                    "ccdx",
                    "ccdy",
                    "jdm",
                    "flag",
                ],
            )
            logging.debug("Number of rows: %d", len(df))

            df_mjd = jd_to_mjd(df["JD"])  # perform time changes all in one place.
            df["mjd"] = df_mjd
            logging.debug("Number of rows: %d", len(df))
            df = df[df["mjd"] > 0]
            logging.debug("Number of rows: %d", len(df))
            df.drop(
                columns=["JD", "chip", "seqno", "ccdx", "ccdy", "jdm", "flag"],
                inplace=True,
            )
        except Exception as err:
            logging.error(f"Error processing 2025 photometry file for {source}: {err}")
            return None

    try:
        calib_text = soup.find("div", id="calib").get_text()
        matches = re.findall(r"[-+]?\d*\.\d+|\d+", calib_text)
        if len(matches) >= 2:
            constant1, constant2 = float(matches[0]), float(matches[3])
            logging.debug("constant1: %f, constant2: %f", constant1, constant2)
        else:
            logging.debug("Could not extract constants.")
            return None

        # drop an ynan or ero values in df['delta_flux']
        df = df[df["delta_flux"] > 0]
        df["mag"] = constant1 - 2.5 * np.log10(df["delta_flux"] + constant2)
        df["magerr"] = 1.09 * df["flux_err"] / (df["delta_flux"] + constant2)
        logging.debug("Number of rows: %d", len(df))
        df.dropna(axis="index", how="any", inplace=True)
        logging.debug("Number of rows: %d", len(df))
        df = df[
            df["mjd"] > 4e4
        ]  # Remove oddball photometric points with implausaible mjd
    except Exception as err:
        logging.error(f"Error processing calibration data for {source}: {err}")
        return None
    df["alert_name"] = source
    df["telescope"] = "MOA"
    df["filter_band"] = filter_band

    return df


def get_prime_lightcurve(source, *, session=None):
    """
    Grabs PRIME lightcurves from the alert pages and loads them into a DataFrame.

    Parameters
    ----------
    source : str
        The PRIME alert name in MULab format, e.g., "PB25001".

    Returns
    -------
    pd.DataFrame
        A DataFrame with columns: mjd, mag, magerr, alert_name, telescope.
    """

    # Convert the source name to match the MOA alert naming convention
    year = "20" + source[2:4]  # Extract year from "MBYYNNN"

    alert_name_url = year + "-BLG-" + source[4:]
    base_url_photometry = f"https://moaprime.massey.ac.nz"
    if int(year) >= 2025:
        base_url = (
            f"https://moaprime.massey.ac.nz/alerts/display/PRIME-"  # 2025-BLG-0001
        )
        event_url = base_url + alert_name_url
    elif int(year) == 2024:  # 2024
        base_url = (
            f"https://moaprime.massey.ac.nz/prime2024/display/PRIME-"  # 2024-BLG-001"
        )
        event_url = base_url + alert_name_url
    else:
        logging.info(f"Year {year} not handled.")
        return None

    session = session or requests.Session()
    logging.debug("get_prime_lightcurve: event url: %s", event_url)
    response = None
    try:
        response = session.get(
            event_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")

    except requests.exceptions.HTTPError as http_err:
        if response.status_code == 404:
            logging.info(f"Error 404: The requested URL was not found: {event_url}")
            return None
        else:
            logging.info(f"HTTP error occurred: {http_err}")
            return None
    except Exception as err:
        logging.error(f"An error occurred: {err}")
        return None
    finally:
        if response is not None:
            response.close()

    # Locate the photometry download link
    photometry_link = None
    for link in soup.find_all("a", href=True):
        if "phot" in link["href"]:  # Looks for photometry file link
            logging.debug("Found photometry link: %s", link["href"])
            photometry_link = link["href"]
            break
    if photometry_link is None:
        logging.debug(f"No photometry file found for {source}")
        return None

    # Construct the full download URL
    photometry_url = base_url_photometry + photometry_link
    logging.debug(" \n next check photometry URL: %s", photometry_url)
    if int(year) == 2024:
        try:
            logging.debug("in try statement 2024")
            response = session.get(
                photometry_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30
            )
            response.raise_for_status()
            data = response.text.splitlines()
            df = pd.read_csv(
                StringIO("\n".join(data)),
                sep=r"\s+",
                comment="#",
                header=None,
                names=["JD", "delta_flux", "flux_err", "junk"],
            )
            logging.debug("Number of rows: %d", len(df))
            df_mjd = jd_to_mjd(df["JD"])  # perform time changes all in one place.
            df["mjd"] = df_mjd
            logging.debug("Number of rows: %d", len(df))
            df = df[df["mjd"] > 0]
            logging.debug("Number of rows: %d", len(df))
            df.drop(columns=["JD", "junk"], inplace=True)
        except Exception as err:
            logging.error(f"Error processing 2024 photometry file for {source}: {err}")
            return None
    if int(year) >= 2025:
        try:
            response = session.get(
                photometry_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30
            )
            response.raise_for_status()
            data = response.text.splitlines()
            df = pd.read_csv(
                StringIO("\n".join(data)),
                sep=r"\s+",
                comment="#",
                header=None,
                names=[
                    "JD",
                    "delta_flux",
                    "flux_err",
                    "chip",
                    "seqno",
                    "ccdx",
                    "ccdy",
                    "jdm",
                    "flag",
                ],
            )
            logging.debug("Number of rows: %d", len(df))

            df_mjd = jd_to_mjd(df["JD"])  # perform time changes all in one place.
            df["mjd"] = df_mjd
            logging.debug("Number of rows: %d", len(df))
            df = df[df["mjd"] > 0]
            logging.debug("Number of rows: %d", len(df))
            df.drop(
                columns=["JD", "chip", "seqno", "ccdx", "ccdy", "jdm", "flag"],
                inplace=True,
            )
        except Exception as err:
            logging.error(f"Error processing 2025 photometry file for {source}: {err}")
            return None

    # Find constants for converting flux to magnitude on source page.
    try:
        calib_text = soup.find("div", id="calib").get_text()
        matches = re.findall(r"[-+]?\d*\.\d+|\d+", calib_text)
        if len(matches) >= 2:
            constant1, constant2 = float(matches[0]), float(matches[3])
            logging.debug("constant1: %f, constant2: %f", constant1, constant2)
        else:
            logging.info("Could not extract constants.")
            return None

        logging.debug("len df before dropping bad delta_flux: %d", len(df))
        df = df[df["delta_flux"] > 0]
        logging.debug("len df after dropping bad delta_flux: %d", len(df))
        df["mag"] = constant1 - 2.5 * np.log10(df["delta_flux"] + constant2)
        df["magerr"] = 1.09 * df["flux_err"] / (df["delta_flux"] + constant2)
        df.dropna(axis="index", how="any", inplace=True)
        logging.debug("Number of rows: %d", len(df))

    except Exception as err:
        logging.error(f"Error processing calibration data for {source}: {err}")
        logging.error(
            "This may be due to the absence of a flux/mag calibration. (2024 data has no calibration)"
        )
        return None
    df["alert_name"] = source
    df["telescope"] = "PRIME"

    return df


def get_ogle_lightcurve(source, *, etag=None, session=None):
    """
    Fetch an OGLE lightcurve over HTTPS. Return None for an unchanged ETag.

    Parameters
    ----------
    source : str
        Source name in MULab format, e.g., "OB160001".
        Valid years: 2002-2026 (excluding 2020-2021).

    Returns
    -------
    pd.DataFrame
        DataFrame with columns: mjd, mag, mag_err, alert_name, telescope.
    """
    alert_year = "20" + str(source[2:4])

    alert_name = source
    pref = alert_name[1]  # 'B', 'D', or 'G'
    if pref == "B":
        prefix = "blg"
    if pref == "D":
        prefix = "dg"
    if pref == "G":
        prefix = "gd"

    # OGLE serves the photometry file from a separate archive host.
    if alert_year in [
        "2011",
        "2012",
        "2013",
        "2014",
        "2015",
        "2016",
        "2017",
        "2018",
        "2019",
        "2022",
        "2023",
        "2024",
        "2025",
        "2026",
    ]:
        url1 = "https://www.astrouw.edu.pl/ogle/ogle4/ews/" + alert_year + "/"
        url2 = prefix + "-" + source[4:8].zfill(4)
        logging.debug("Fetching an OGLE-IV light curve")
    elif alert_year in [
        "2002",
        "2003",
        "2004",
        "2005",
        "2006",
        "2007",
        "2008",
        "2009",
        "2010",
    ]:
        url1 = "https://www.astrouw.edu.pl/ogle/ogle3/ews/" + alert_year + "/"
        url2 = prefix + "-" + source[5:8].zfill(3)
        logging.debug("Early years: 2002-2010")
    else:
        raise ValueError(f"Invalid year for OGLE alert {source}")

    url = url1 + url2 + "/phot.dat"
    logging.debug("GET_OGLE_LIGHTCURVE. URL: %s", url)
    client = session or requests
    headers = {"If-None-Match": etag} if etag else None
    response = client.get(url, headers=headers, timeout=30)
    if response.status_code == 304:
        return None
    response.raise_for_status()
    flo = BytesIO(response.content)

    # Parse the photometry file into a DataFrame
    # OGLE timestamps are in HJD.
    df = pd.read_fwf(
        flo,
        header=None,
        names=["hjd", "mag", "mag_err", "see", "sky"],
        widths=[14, 7, 6, 5, 8],
    )

    # Add additional columns for alert name and telescope
    df["alert_name"] = source
    df["telescope"] = "OGLE"

    # Change HJD to MJD
    # Call the time_validation function to do this
    df["mjd"] = jd_to_mjd(df["hjd"])

    # Select relevant columns
    cols = ["mjd", "mag", "mag_err", "telescope", "alert_name"]
    df = df[cols]
    df.attrs["ogle_etag"] = response.headers.get("ETag")
    logging.debug(f"Data retrieved for alert: {alert_name}")
    return df


def parse_kmtnet_filename(pysis_name):
    """
    Parse KMTNet pysis filename to extract telescope site and filter.

    Parameters
    ----------
    pysis_name : str
        KMTNet pysis filename (e.g., 'KMTA22_I.pysis')

    Returns
    -------
    tuple
        (telescope_name, filter_band) where telescope_name is the full name
        and filter_band is 'I' or 'V'

    Examples
    --------
    - KMTA22_I.pysis -> ('KMTNet-SAAO', 'I')
    - KMTC22_V.pysis -> ('KMTNet-CTIO', 'V')
    - KMTS22_I.pysis -> ('KMTNet-SSO', 'I')
    """
    telescope_map = {"A": "KMTNet-SAAO", "C": "KMTNet-CTIO", "S": "KMTNet-SSO"}

    # Extract telescope code (4th character) and filter (after underscore)
    telescope_code = pysis_name[3]  # 'A', 'C', or 'S'
    filter_band = pysis_name.split("_")[1].split(".")[0]  # 'I' or 'V'

    return telescope_map.get(telescope_code), filter_band


def get_kmtnet_lightcurve(source, *, session=None):
    """
    Function that grabs KMTNet I-band lightcurves from the alert pages
    and prepares them for upload to mntleaf.

    Parameters
    ----------
    source: str
        Name of alert in MULab format
        Valid choices are 2016 - 2025, inclusive.

    Outputs
    -------
    DataFrame
    Columns are mjd, mag, mag_err, alert_name, telescope (the pysis name),
    telescope_site, filter_band (always 'I'), and origin.
    """
    # Figure out how many objects there are by counting how many columns
    # there are on the alert page.
    year = "20" + str(source[2:4])
    alert_number = source[-4:]
    if int(year) < 2010:
        logging.debug("KMTNET only has alerts from 2010 onwards.")
        return None
    if int(year) > 2030:
        logging.debug("KMTNET only has alerts after current.")
        return None

    time.sleep(1)  # Avoid overloading the server
    client = session or requests
    url = (
        "https://kmtnet.kasi.re.kr/~ulens/event/"
        + year
        + "/view.php?event=KMT-"
        + year
        + "-BLG-"
        + alert_number
    )
    logging.debug("Attempting KMTNET URL: %s", url)
    response = client.get(url, timeout=30)
    try:
        response.raise_for_status()
        html = response.content
    finally:
        response.close()
    soup = BeautifulSoup(html, "html.parser")

    # Get the names of all the different lightcurve files (pysis names).
    links = soup.find_all("a", href=True)
    logging.debug("\n KMTNET Links: %s", links)
    pysis_names_all = links[3].get_text(separator=",").split(",")
    logging.debug("\n KMTNET pysis_names: %s", pysis_names_all)
    pysis_names = links[3].get_text(separator=",").split(",")[:-2]

    # Debug: Show what pysis files we found
    logging.debug(f"Found {len(pysis_names)} pysis files:")
    for name in pysis_names:
        if name.strip():
            logging.debug(f"  {name.strip()}")

    # Process only I-band lightcurves from all telescopes (V-band excluded for now)
    df_all = pd.DataFrame()
    processed_files = []
    skipped_files = []

    for pysis_name in pysis_names:
        pysis_name = pysis_name.strip()
        if not pysis_name:
            continue

        logging.debug("Attempting KMTNET lightcurve for pysis_name: %s", pysis_name)
        # Process only I-band data
        if "_I.pysis" in pysis_name:
            processed_files.append(pysis_name)
            # Parse telescope site and filter from filename
            telescope_site, filter_band = parse_kmtnet_filename(pysis_name)
            logging.debug(
                f"update_mntleaf.py, get_kmtnet_lightcurve: {telescope_site}, {filter_band}"
            )

            if telescope_site is None:
                logging.warning(
                    f"Could not parse telescope site from filename: {pysis_name}"
                )
                skipped_files.append(pysis_name)
                continue

            # Grab the photometry for each alert's lightcurve data into a pandas dataframe.
            url = (
                "https://kmtnet.kasi.re.kr/~ulens/event/"
                + year
                + "/data/KB"
                + year[2:]
                + alert_number
                + "/pysis/"
                + pysis_name
            )

            photometry_response = client.get(url, timeout=30)
            try:
                photometry_response.raise_for_status()
                bytes_data = photometry_response.content
            finally:
                photometry_response.close()
            df = pd.read_csv(
                BytesIO(bytes_data),
                sep=r"\s+",
                skiprows=1,
                header=None,
                names=[
                    "jd",
                    "Delta_flux",
                    "flux_err",
                    "mag",
                    "mag_err",
                    "fwhm",
                    "sky",
                    "secz",
                ],
            )
            df["alert_name"] = "KB" + year[2:] + alert_number  # str(nn).zfill(4)
            df["telescope"] = pysis_name  # Keep original pysis filename
            df["telescope_site"] = telescope_site  # Specific telescope name
            df["filter_band"] = filter_band  # Filter (I or V)
            df["origin"] = telescope_site  # Use telescope-specific origin

            logging.debug("Updating KMTNET lightcurve timestamps to MJD.")
            # All time conversions in one place.
            df_mjd = correct_kmtnet_photometry_jd(df["jd"], year)
            df["mjd"] = df_mjd
            df_all = pd.concat([df_all, df], ignore_index=True)
            logging.debug(
                f"Added {len(df)} points from {pysis_name} ({telescope_site} {filter_band})"
            )
        else:
            skipped_files.append(pysis_name)

    # Debug: Show processing summary
    logging.debug(f"  Processed files: {len(processed_files)}")
    for f in processed_files:
        logging.debug(f"    ✓ {f}")
    logging.debug(f"  Skipped files: {len(skipped_files)}")
    for f in skipped_files:
        logging.debug(f"    ✗ {f}")

    if not df_all.empty:
        logging.debug("min/max jd: %f %f", df_all["mjd"].min(), df_all["mjd"].max())
        logging.debug("Finished get_kmtnet_lightcurve. Final summary:")
        logging.debug(f"  Total data points: {len(df_all)}")

        # Show telescope distribution (I-band only)
        if "telescope_site" in df_all.columns:
            telescope_counts = df_all["telescope_site"].value_counts()
            logging.debug(f"  Telescope distribution: {telescope_counts.to_dict()}")
    else:
        logging.warning("No KMTNet data found for source: %s", source)

    return df_all


def extract_first_float(text):
    match = re.search(r"[-+]?\d*\.\d+|\d+", text)
    return float(match.group()) if match else None


def calculate_srcfrac(mag_src, mag_base):
    """
    Calculate the source flux fraction srcfrac given
    source magnitude mag_src and baseline magnitude mag_base.
    """
    exp = -0.4 * (mag_src - mag_base)
    srcfrac = 10**exp

    return srcfrac
