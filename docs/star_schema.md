# Star Schema — Atlas Retail BI

## Schéma en étoile

```
                        dim_date
                       ┌─────────────────┐
                       │ date_id (PK)     │
                       │ date             │
                       │ year             │
                       │ quarter          │
                       │ month            │
                       │ day              │
                       │ weekday          │
                       └────────┬────────┘
                                │
  dim_product                   │                 dim_customer
 ┌─────────────────┐            │                ┌─────────────────┐
 │ product_id (PK) │            │                │ customer_id (PK)│
 │ product_name    │            │                │ customer_name   │
 │ category        │            │                │ segment         │
 │ unit_cost_mad   │            │                │ city            │
 └────────┬────────┘            │                └───────┬─────────┘
          │                     │                        │
          │         ┌───────────┴────────────┐           │
          └────────►│       fact_sales        │◄──────────┘
                    ├────────────────────────┤
                    │ line_id (PK)           │
                    │ order_id               │
                    │ date_id (FK)           │
                    │ product_id (FK)        │
                    │ customer_id (FK)       │
                    │ store_id (FK)          │
                    │ quantity               │
                    │ unit_price_mad         │
                    │ discount_rate          │
                    │ unit_cost_mad          │
                    │ net_revenue            │
                    │ cost                   │
                    │ gross_profit           │
                    └───────────┬────────────┘
                                │
                       ┌────────┴────────┐
                       │   dim_store     │
                       ├─────────────────┤
                       │ store_id (PK)   │
                       │ store_name      │
                       │ city            │
                       │ region          │
                       └─────────────────┘
```

---

## Description des tables

### fact_sales — Table de faits
| Colonne | Type | Description |
|---------|------|-------------|
| line_id | VARCHAR (PK) | Identifiant unique de la ligne |
| order_id | VARCHAR | Identifiant de la commande |
| date_id | INTEGER (FK) | Clé vers dim_date (format YYYYMMDD) |
| product_id | VARCHAR (FK) | Clé vers dim_product |
| customer_id | VARCHAR (FK) | Clé vers dim_customer |
| store_id | VARCHAR (FK) | Clé vers dim_store |
| quantity | INTEGER | Quantité vendue |
| unit_price_mad | DOUBLE | Prix unitaire en MAD |
| discount_rate | DOUBLE | Taux de remise (0 à 1) |
| unit_cost_mad | DOUBLE | Coût unitaire en MAD |
| net_revenue | DOUBLE | quantity × unit_price × (1 - discount) |
| cost | DOUBLE | quantity × unit_cost |
| gross_profit | DOUBLE | net_revenue - cost |

### dim_date — Dimension Date
| Colonne | Type | Description |
|---------|------|-------------|
| date_id | INTEGER (PK) | Format YYYYMMDD ex: 20250101 |
| date | DATE | Date complète |
| year | INTEGER | Année |
| quarter | INTEGER | Trimestre (1-4) |
| month | INTEGER | Mois (1-12) |
| day | INTEGER | Jour (1-31) |
| weekday | VARCHAR | Nom du jour ex: Monday |

### dim_product — Dimension Produit
| Colonne | Type | Description |
|---------|------|-------------|
| product_id | VARCHAR (PK) | ex: P001 |
| product_name | VARCHAR | Nom du produit |
| category | VARCHAR | Electronique, Mobilier, Vêtements, Accessoires |
| unit_cost_mad | DOUBLE | Coût unitaire en MAD |

### dim_customer — Dimension Client
| Colonne | Type | Description |
|---------|------|-------------|
| customer_id | VARCHAR (PK) | ex: C0001 |
| customer_name | VARCHAR | Nom synthétique |
| segment | VARCHAR | Consumer, Home Office, Corporate |
| city | VARCHAR | Ville de résidence |

### dim_store — Dimension Magasin
| Colonne | Type | Description |
|---------|------|-------------|
| store_id | VARCHAR (PK) | ex: S01 |
| store_name | VARCHAR | Nom du magasin |
| city | VARCHAR | Agadir, Casablanca, Marrakech, Rabat |
| region | VARCHAR | Région du magasin |

---

## Données

| Table | Lignes |
|-------|--------|
| fact_sales | 59,808 |
| dim_date | 699 |
| dim_product | 100 |
| dim_customer | 1,000 |
| dim_store | 8 |

## Sources

| Table | Source |
|-------|--------|
| dim_product | `data/source/products.xlsx` |
| dim_customer | `data/source/customers.sqlite` |
| dim_store | `data/source/stores.json` (via API) |
| fact_sales | `data/source/clean/sales.csv` |
| dim_date | Générée automatiquement (2025-01-01 → 2026-11-30) |
