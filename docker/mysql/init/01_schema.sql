-- Billing Point (Clothing & Textile POS) MySQL 8.0 Schema & Seed Data
CREATE DATABASE IF NOT EXISTS billing_point
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE billing_point;

CREATE TABLE IF NOT EXISTS customers (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    phone VARCHAR(20) NOT NULL,
    email VARCHAR(180) NULL,
    address TEXT NULL,
    gstin VARCHAR(64) NULL,
    udhaar_balance DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    store_credit_balance DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_customers_phone (phone)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS suppliers (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    phone VARCHAR(20) NULL,
    gstin VARCHAR(64) NULL,
    address TEXT NULL,
    balance_owed DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS products (
    id INT AUTO_INCREMENT PRIMARY KEY,
    sku VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(150) NOT NULL,
    category VARCHAR(80) NOT NULL,
    brand VARCHAR(80) NULL,
    fabric VARCHAR(80) NULL,
    unit_type ENUM('PCS', 'METRE') NOT NULL DEFAULT 'PCS',
    gst_rate DECIMAL(5, 2) NOT NULL DEFAULT 5.00,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS product_variants (
    id INT AUTO_INCREMENT PRIMARY KEY,
    product_id INT NOT NULL,
    barcode VARCHAR(80) NOT NULL UNIQUE,
    size VARCHAR(32) NOT NULL DEFAULT 'Free',
    colour VARCHAR(48) NOT NULL DEFAULT 'Default',
    purchase_price DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    selling_price DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    stock_qty DECIMAL(10, 2) NOT NULL DEFAULT 0.00,
    min_stock_level DECIMAL(10, 2) NOT NULL DEFAULT 5.00,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_variants_product FOREIGN KEY (product_id) REFERENCES products(id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    INDEX idx_variants_barcode (barcode)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS invoices (
    id INT AUTO_INCREMENT PRIMARY KEY,
    invoice_number VARCHAR(50) NOT NULL UNIQUE,
    customer_id INT NOT NULL,
    status ENUM('DRAFT', 'PAID', 'PARTIAL', 'UDHAAR', 'CANCELLED') NOT NULL DEFAULT 'PAID',
    issue_date DATE NOT NULL,
    subtotal DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    item_discount_total DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    bill_discount DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    gst_total DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    grand_total DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    paid_cash DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    paid_upi DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    paid_card DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    paid_store_credit DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    udhaar_added DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    notes TEXT NULL,
    version INT NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_invoices_customer FOREIGN KEY (customer_id) REFERENCES customers(id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS invoice_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    invoice_id INT NOT NULL,
    variant_id INT NULL,
    description VARCHAR(255) NOT NULL,
    unit_type ENUM('PCS', 'METRE') NOT NULL DEFAULT 'PCS',
    quantity DECIMAL(10, 2) NOT NULL DEFAULT 1.00,
    unit_price DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    discount_amount DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    gst_rate DECIMAL(5, 2) NOT NULL DEFAULT 5.00,
    gst_amount DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    cost_price DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    line_total DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    CONSTRAINT fk_inv_items_invoice FOREIGN KEY (invoice_id) REFERENCES invoices(id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_inv_items_variant FOREIGN KEY (variant_id) REFERENCES product_variants(id)
        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS purchases (
    id INT AUTO_INCREMENT PRIMARY KEY,
    purchase_number VARCHAR(50) NOT NULL UNIQUE,
    supplier_id INT NOT NULL,
    supplier_invoice_no VARCHAR(80) NULL,
    purchase_date DATE NOT NULL,
    subtotal DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    input_gst_total DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    grand_total DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    amount_paid DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    balance_due DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    notes TEXT NULL,
    version INT NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_purchases_supplier FOREIGN KEY (supplier_id) REFERENCES suppliers(id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS purchase_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    purchase_id INT NOT NULL,
    variant_id INT NOT NULL,
    quantity DECIMAL(10, 2) NOT NULL DEFAULT 1.00,
    unit_cost DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    gst_rate DECIMAL(5, 2) NOT NULL DEFAULT 5.00,
    gst_amount DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    line_total DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    CONSTRAINT fk_purch_items_purchase FOREIGN KEY (purchase_id) REFERENCES purchases(id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_purch_items_variant FOREIGN KEY (variant_id) REFERENCES product_variants(id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sales_returns (
    id INT AUTO_INCREMENT PRIMARY KEY,
    return_number VARCHAR(50) NOT NULL UNIQUE,
    invoice_id INT NOT NULL,
    customer_id INT NOT NULL,
    return_type ENUM('RETURN_CREDIT', 'EXCHANGE', 'MIXED') NOT NULL DEFAULT 'RETURN_CREDIT',
    refund_credit_amount DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    notes TEXT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_returns_invoice FOREIGN KEY (invoice_id) REFERENCES invoices(id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_returns_customer FOREIGN KEY (customer_id) REFERENCES customers(id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sales_return_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    sales_return_id INT NOT NULL,
    variant_id INT NOT NULL,
    quantity DECIMAL(10, 2) NOT NULL DEFAULT 1.00,
    action_type ENUM('RETURN_CREDIT', 'EXCHANGE') NOT NULL DEFAULT 'RETURN_CREDIT',
    exchange_variant_id INT NULL,
    refund_amount DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    exchange_amount DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    CONSTRAINT fk_ret_items_return FOREIGN KEY (sales_return_id) REFERENCES sales_returns(id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_ret_items_variant FOREIGN KEY (variant_id) REFERENCES product_variants(id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_ret_items_exch_variant FOREIGN KEY (exchange_variant_id) REFERENCES product_variants(id)
        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS udhaar_payments (
    id INT AUTO_INCREMENT PRIMARY KEY,
    receipt_number VARCHAR(50) NOT NULL UNIQUE,
    customer_id INT NOT NULL,
    payment_date DATE NOT NULL,
    amount DECIMAL(12, 2) NOT NULL,
    payment_mode ENUM('CASH', 'UPI', 'CARD', 'BANK') NOT NULL DEFAULT 'CASH',
    balance_after DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    notes VARCHAR(255) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_udhaar_customer FOREIGN KEY (customer_id) REFERENCES customers(id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    INDEX idx_udhaar_cust_date (customer_id, payment_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS supplier_payments (
    id INT AUTO_INCREMENT PRIMARY KEY,
    voucher_number VARCHAR(50) NOT NULL UNIQUE,
    supplier_id INT NOT NULL,
    payment_date DATE NOT NULL,
    amount DECIMAL(12, 2) NOT NULL,
    payment_mode ENUM('CASH', 'UPI', 'BANK', 'CHEQUE') NOT NULL DEFAULT 'BANK',
    reference_no VARCHAR(80) NULL,
    balance_after DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    notes VARCHAR(255) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_sup_pay_supplier FOREIGN KEY (supplier_id) REFERENCES suppliers(id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    INDEX idx_sup_pay_date (supplier_id, payment_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS store_settings (
    id INT AUTO_INCREMENT PRIMARY KEY,
    store_name VARCHAR(150) NOT NULL DEFAULT 'Billing Point Textiles',
    tagline VARCHAR(200) NULL,
    phone VARCHAR(30) NULL,
    email VARCHAR(180) NULL,
    gstin VARCHAR(64) NULL,
    address TEXT NULL,
    invoice_footer VARCHAR(255) NULL DEFAULT 'Exchange within 7 days with original tag & bill.',
    thermal_width INT NOT NULL DEFAULT 32,
    printer_type VARCHAR(40) NOT NULL DEFAULT 'Thermal Printer',
    paper_size VARCHAR(40) NOT NULL DEFAULT 'Thermal 2-inch (58mm)',
    invoice_layout VARCHAR(40) NOT NULL DEFAULT 'Compact POS',
    show_gstin TINYINT(1) NOT NULL DEFAULT 1,
    show_item_discount TINYINT(1) NOT NULL DEFAULT 1,
    print_copies INT NOT NULL DEFAULT 1,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS document_change_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    entity_type VARCHAR(50) NOT NULL,
    entity_id INT NOT NULL,
    document_ref VARCHAR(100) NOT NULL,
    version INT NOT NULL DEFAULT 1,
    action ENUM('CREATE', 'UPDATE', 'STATUS_CHANGE', 'DELETE') NOT NULL,
    actor VARCHAR(100) NOT NULL DEFAULT 'system',
    summary VARCHAR(255) NOT NULL,
    diff_json JSON NULL,
    previous_snapshot JSON NULL,
    new_snapshot JSON NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_change_entity (entity_type, entity_id),
    INDEX idx_change_doc_ref (document_ref),
    INDEX idx_change_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Seed Data for Clothing & Textile Shop
INSERT INTO customers (name, phone, email, address, gstin, udhaar_balance, store_credit_balance) VALUES
('Walk-in Customer', '9999999999', NULL, 'Counter Sale', NULL, 0.00, 0.00),
('Priya Sharma', '9876543210', 'priya@example.com', '12 MG Road, Jaipur', NULL, 500.00, 0.00),
('Rohan Textiles', '9820012345', 'accounts@rohantextiles.example', '45 Cloth Market, Surat', '24AAACR1234F1Z5', 0.00, 250.00);

INSERT INTO suppliers (name, phone, gstin, address, balance_owed) VALUES
('Surat Silk Mills', '9811122233', '24AAACS9876K1Z2', 'Ring Road Textile Market, Surat', 12500.00),
('Raymond Wholesale Hub', '9822233344', '27AAACR5555M1Z8', 'Kalbadevi, Mumbai', 0.00);

INSERT INTO products (sku, name, category, brand, fabric, unit_type, gst_rate) VALUES
('SAR-KAN-01', 'Kanjeevaram Silk Saree', 'Saree', 'Nalli', 'Pure Silk', 'PCS', 5.00),
('SHRT-LIN-02', 'Linen Formal Shirt', 'Shirt', 'Raymond', 'Linen', 'PCS', 12.00),
('JEAN-DEN-03', 'Slim Fit Denim Jeans', 'Jeans', 'Levis', 'Cotton Denim', 'PCS', 12.00),
('FAB-COT-04', 'Printed Cotton Suit Fabric', 'Fabric', 'FabIndia', 'Cotton', 'METRE', 5.00);

INSERT INTO product_variants (product_id, barcode, size, colour, purchase_price, selling_price, stock_qty, min_stock_level) VALUES
(1, '8901001001', 'Free', 'Maroon Gold', 3200.00, 4500.00, 8.00, 3.00),
(2, '8901002001', 'M', 'White', 750.00, 1299.00, 15.00, 5.00),
(2, '8901002002', 'L', 'Sky Blue', 750.00, 1299.00, 4.00, 5.00),
(3, '8901003001', '32', 'Indigo', 1100.00, 1899.00, 12.00, 4.00),
(4, '8901004001', '44-inch', 'Mustard Floral', 180.00, 320.00, 45.50, 10.00);

INSERT INTO document_change_logs (entity_type, entity_id, document_ref, version, action, actor, summary, diff_json, previous_snapshot, new_snapshot)
VALUES (
    'product',
    1,
    'SAR-KAN-01',
    1,
    'CREATE',
    'seed',
    'Seeded initial clothing catalog & variants',
    JSON_OBJECT('sku', JSON_ARRAY(NULL, 'SAR-KAN-01')),
    NULL,
    JSON_OBJECT('sku', 'SAR-KAN-01', 'name', 'Kanjeevaram Silk Saree', 'gst_rate', 5.00)
);
