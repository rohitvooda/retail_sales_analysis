# Retail Sales Data Analysis using PostgreSQL

![SQL](https://img.shields.io/badge/SQL-PostgreSQL-blue)
![Database](https://img.shields.io/badge/Database-Retail%20Sales-orange)
![Level](https://img.shields.io/badge/Level-Beginner--Intermediate-green)

## Project Overview

**Project Title:** Retail Sales Data Analysis  
**Project Level:** Beginner–Intermediate  
**Database:** PostgreSQL  
**Database Name:** `p1_retail_db`

This project focuses on analyzing retail sales data using PostgreSQL. The objective is to explore transactional data, clean missing records, identify customer purchasing patterns, and extract meaningful business insights using SQL queries.

The project demonstrates practical SQL skills commonly used in data analytics and business intelligence.

## Project Objectives

1. **Database Setup:** Create and populate a retail sales database using the provided dataset.
2. **Data Cleaning:** Identify and handle missing or NULL values.
3. **Exploratory Data Analysis:** Explore customer demographics, product categories, and sales transactions.
4. **Business Analysis:** Answer business questions using SQL queries and aggregate functions.
5. **Business Insights:** Identify sales trends, customer behaviour, and category performance.

## Technologies Used

- PostgreSQL
- pgAdmin 4
- SQL
- Git and GitHub

## Database Structure

Database: `p1_retail_db`

Table: `retail_sales`

| Column | Data Type | Description |
|---|---|---|
| transactions_id | INT | Unique transaction ID |
| sale_date | DATE | Date of sale |
| sale_time | TIME | Time of sale |
| customer_id | INT | Customer ID |
| gender | VARCHAR(10) | Customer gender |
| age | INT | Customer age |
| category | VARCHAR(35) | Product category |
| quantity | INT | Quantity purchased |
| price_per_unit | FLOAT | Price per unit |
| cogs | FLOAT | Cost of goods sold |
| total_sale | FLOAT | Total transaction amount |

## 1. Database Setup

```sql
CREATE DATABASE p1_retail_db;

CREATE TABLE retail_sales
(
    transactions_id INT PRIMARY KEY,
    sale_date DATE,
    sale_time TIME,
    customer_id INT,
    gender VARCHAR(10),
    age INT,
    category VARCHAR(35),
    quantity INT,
    price_per_unit FLOAT,
    cogs FLOAT,
    total_sale FLOAT
);
```

## 2. Data Exploration and Cleaning

### Basic Data Exploration

**Total number of transactions**

```sql
SELECT COUNT(*)
FROM retail_sales;
```

**Unique customers**

```sql
SELECT COUNT(DISTINCT customer_id)
FROM retail_sales;
```

**Available product categories**

```sql
SELECT DISTINCT category
FROM retail_sales;
```

### Handling Missing Values

Identify records containing NULL values:

```sql
SELECT *
FROM retail_sales
WHERE
    sale_date IS NULL
    OR sale_time IS NULL
    OR customer_id IS NULL
    OR gender IS NULL
    OR age IS NULL
    OR category IS NULL
    OR quantity IS NULL
    OR price_per_unit IS NULL
    OR cogs IS NULL
    OR total_sale IS NULL;
```

Remove incomplete records when appropriate:

```sql
DELETE FROM retail_sales
WHERE
    sale_date IS NULL
    OR sale_time IS NULL
    OR customer_id IS NULL
    OR gender IS NULL
    OR age IS NULL
    OR category IS NULL
    OR quantity IS NULL
    OR price_per_unit IS NULL
    OR cogs IS NULL
    OR total_sale IS NULL;
```

## 3. Business Questions and SQL Analysis

### Q1. Retrieve all sales made on November 5, 2022.

```sql
SELECT *
FROM retail_sales
WHERE sale_date = '2022-11-05'
ORDER BY sale_time ASC;
```

### Q2. Retrieve Clothing transactions where quantity sold is greater than 4 during November 2022.

```sql
SELECT *
FROM retail_sales
WHERE category = 'Clothing'
AND quantity > 4
AND sale_date BETWEEN '2022-11-01' AND '2022-11-30';
```

### Q3. Calculate total sales for each product category.

```sql
SELECT
    category,
    SUM(total_sale) AS total_sales,
    COUNT(*) AS total_orders
FROM retail_sales
GROUP BY category
ORDER BY total_sales DESC;
```

### Q4. Find the average age of customers purchasing Beauty products.

```sql
SELECT
    ROUND(AVG(age), 2) AS average_age
FROM retail_sales
WHERE category = 'Beauty';
```

### Q5. Find transactions where total sales exceed 1000.

```sql
SELECT *
FROM retail_sales
WHERE total_sale > 1000
ORDER BY total_sale DESC;
```

### Q6. Calculate the number of transactions by gender in each category.

```sql
SELECT
    category,
    gender,
    COUNT(transactions_id) AS total_transactions
FROM retail_sales
GROUP BY category, gender
ORDER BY category;
```

### Q7. Calculate average monthly sales and identify the best-selling month in each year.

```sql
WITH monthly_sales AS
(
    SELECT
        EXTRACT(YEAR FROM sale_date) AS sales_year,
        EXTRACT(MONTH FROM sale_date) AS sales_month,
        AVG(total_sale) AS average_sale
    FROM retail_sales
    GROUP BY
        EXTRACT(YEAR FROM sale_date),
        EXTRACT(MONTH FROM sale_date)
),
ranked_sales AS
(
    SELECT *,
        RANK() OVER (
            PARTITION BY sales_year
            ORDER BY average_sale DESC
        ) AS sales_rank
    FROM monthly_sales
)
SELECT *
FROM ranked_sales
WHERE sales_rank = 1
ORDER BY sales_year;
```

### Q8. Find the top 5 customers based on total sales.

```sql
SELECT
    customer_id,
    SUM(total_sale) AS total_sales
FROM retail_sales
GROUP BY customer_id
ORDER BY total_sales DESC
LIMIT 5;
```

### Q9. Calculate the number of unique customers in each category.

```sql
SELECT
    category,
    COUNT(DISTINCT customer_id) AS unique_customers
FROM retail_sales
GROUP BY category
ORDER BY unique_customers DESC;
```

### Q10. Calculate the number of orders in each shift.

**Shift Classification:**
- Morning: Before 12 PM.
- Afternoon: 12 PM to 5 PM.
- Evening: After 5 PM.

```sql
WITH hourly_sales AS
(
    SELECT *,
        CASE
            WHEN EXTRACT(HOUR FROM sale_time) < 12
                THEN 'Morning'
            WHEN EXTRACT(HOUR FROM sale_time) BETWEEN 12 AND 17
                THEN 'Afternoon'
            ELSE 'Evening'
        END AS shift
    FROM retail_sales
)
SELECT
    shift,
    COUNT(transactions_id) AS total_orders
FROM hourly_sales
GROUP BY shift
ORDER BY
    CASE
        WHEN shift = 'Morning' THEN 1
        WHEN shift = 'Afternoon' THEN 2
        ELSE 3
    END;
```

## 4. Key Business Insights

The following business areas are explored through the SQL analysis:

- **Customer Demographics:** Understand customer age and gender distribution.
- **Category Performance:** Compare sales performance across product categories.
- **High-Value Transactions:** Identify transactions exceeding 1000.
- **Monthly Sales Trends:** Identify the strongest months based on average transaction value.
- **Customer Insights:** Identify top-spending customers and unique customers by category.
- **Sales Timing:** Understand transaction distribution across different shifts.

## 5. SQL Concepts Demonstrated

- SELECT, WHERE and ORDER BY
- AND, BETWEEN and comparison operators
- Aggregate functions: SUM(), AVG(), COUNT()
- GROUP BY and HAVING
- DISTINCT and COUNT(DISTINCT)
- Common Table Expressions (CTEs)
- Window Functions
- RANK() and PARTITION BY
- CASE WHEN statements
- Date and time functions
- Data cleaning and NULL handling

## 6. Future Enhancements

- Build an interactive Power BI dashboard.
- Create additional customer segmentation analysis.
- Perform monthly and yearly sales comparisons.
- Develop more advanced business intelligence reports.

## 7. Project Conclusion

This project demonstrates how PostgreSQL can be used to transform raw retail transaction data into meaningful business insights.

Through data cleaning, exploratory analysis, aggregate functions, CTEs, and window functions, the project provides practical experience in solving real-world business problems using SQL.

## Author

**Rohit Vooda**

- GitHub: [@rohitvooda](https://github.com/rohitvooda)
- LinkedIn: [Connect with me](https://www.linkedin.com/in/vooda-rohit-928186321/)

---

*This project is part of my Data Analytics and SQL learning journey.*