import pandas as pd
import mysql.connector
import re
import time
import random
import string
import json
from datetime import datetime

# ================= CONFIG =================
DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "aps_bom"
}

EXCEL_FILE = "rangeWithSpecs(1201-1400).xlsx"

CHUNK_SIZE = 200
DB_BATCH_SIZE = 100  # smaller batches = safer
# =========================================


# ================= HELPERS =================
def slugify(text):
    text = text.lower()
    text = re.sub(r'[^a-zA-Z0-9\s]', '', text)
    text = re.sub(r'\s+', '-', text).strip('-')
    rand = ''.join(random.choices(string.ascii_lowercase + string.digits, k=5))
    return f"{text}-{rand}"


def safe_str(value):
    return "" if pd.isna(value) else str(value).strip()


def safe_spec(value):
    if pd.isna(value):
        return json.dumps({"value": ""})
    return json.dumps({"value": str(value)[:2000]})  # limit size


# ================= DB CONNECTION =================
conn = mysql.connector.connect(**DB_CONFIG)
cursor = conn.cursor(dictionary=True)
conn.autocommit = False


# ================= PRELOAD =================
def preload_data():
    cursor.execute("SELECT id, name FROM categories")
    categories = {row["name"]: row["id"] for row in cursor.fetchall()}

    cursor.execute("SELECT id, name FROM brands")
    brands = {row["name"]: row["id"] for row in cursor.fetchall()}

    cursor.execute("SELECT id, category_id, name FROM subcategories")
    subcategories = {
        f"{row['category_id']}|{row['name']}": row["id"]
        for row in cursor.fetchall()
    }

    cursor.execute("SELECT id, category_id, subcategory_id, name FROM child_categories")
    childcategories = {
        f"{row['category_id']}|{row['subcategory_id']}|{row['name']}": row["id"]
        for row in cursor.fetchall()
    }

    return categories, subcategories, childcategories, brands


categories, subcategories, childcategories, brands = preload_data()


# ================= INSERT HELPERS =================
def insert_category(name):
    cursor.execute(
        "INSERT INTO categories (name, slug, status, created_at) VALUES (%s, %s, 1, %s)",
        (name, slugify(name), datetime.now())
    )
    conn.commit()
    return cursor.lastrowid


def insert_subcategory(category_id, name):
    cursor.execute(
        "INSERT INTO subcategories (category_id, name, slug, status, created_at) VALUES (%s, %s, %s, 1, %s)",
        (category_id, name, slugify(name), datetime.now())
    )
    conn.commit()
    return cursor.lastrowid


def insert_childcategory(category_id, subcategory_id, name):
    cursor.execute(
        "INSERT INTO child_categories (category_id, subcategory_id, name, slug, status, created_at) VALUES (%s, %s, %s, %s, 1, %s)",
        (category_id, subcategory_id, name, slugify(name), datetime.now())
    )
    conn.commit()
    return cursor.lastrowid


def insert_brand(name):
    cursor.execute(
        "INSERT INTO brands (name, slug, status, created_at) VALUES (%s, %s, 1, %s)",
        (name, slugify(name), datetime.now())
    )
    conn.commit()
    return cursor.lastrowid


# ================= PROCESS CHUNK =================
def process_chunk(df):
    global categories, subcategories, childcategories, brands

    products = []
    now = datetime.now()

    for row in df.itertuples(index=False):
        try:
            if pd.isna(row[0]):
                continue

            product_name = safe_str(row[0])
            category_name = safe_str(row[4])
            subcat_name = safe_str(row[5])
            childcat_name = safe_str(row[6])
            brand_name = safe_str(row[2])

            # CATEGORY
            if category_name and category_name not in categories:
                cid = insert_category(category_name)
                categories[category_name] = cid
            category_id = categories.get(category_name)

            # SUBCATEGORY
            sub_key = f"{category_id}|{subcat_name}"
            if category_id and subcat_name and sub_key not in subcategories:
                sid = insert_subcategory(category_id, subcat_name)
                subcategories[sub_key] = sid
            subcategory_id = subcategories.get(sub_key)

            # CHILD CATEGORY
            child_key = f"{category_id}|{subcategory_id}|{childcat_name}"
            if category_id and subcategory_id and childcat_name and child_key not in childcategories:
                cid = insert_childcategory(category_id, subcategory_id, childcat_name)
                childcategories[child_key] = cid
            childcategory_id = childcategories.get(child_key)

            # BRAND
            if brand_name and brand_name not in brands:
                bid = insert_brand(brand_name)
                brands[brand_name] = bid
            brand_id = brands.get(brand_name)

            # PRODUCT DATA
            products.append((
                category_id,
                subcategory_id,
                childcategory_id,
                brand_id,
                product_name,
                safe_str(row[1]),
                "https://manage.aps-bom.com/product_image.png",
                safe_str(row[3]),
                safe_spec(row[7]),
                0,
                0,
                100000,
                slugify(product_name),
                1,
                0,
                now
            ))

        except Exception as e:
            print(f"Error in row: {row}")
            print(e)
            continue

    # ================= BULK INSERT =================
    if products:
        for i in range(0, len(products), DB_BATCH_SIZE):
            batch = products[i:i + DB_BATCH_SIZE]

            cursor.executemany("""
                INSERT INTO products (
                    category_id, subcategory_id, childcategory_id, brand_id,
                    name, code, image, description, specification,
                    price, discount_price, stock, slug, status, has_variant, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, batch)

            conn.commit()


# ================= RUN =================
def run_import():
    print("Starting import...")

    df = pd.read_excel(EXCEL_FILE, header=None)
    total_rows = len(df)

    print(f"Total rows: {total_rows}")

    for start in range(0, total_rows, CHUNK_SIZE):
        chunk = df.iloc[start:start + CHUNK_SIZE]
        process_chunk(chunk)

        print(f"Processed rows {start} to {start + len(chunk)}")

    print("Import completed!")


if __name__ == "__main__":
    run_import()
    cursor.close()
    conn.close()