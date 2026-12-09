-- Pharmacy sync: CHAIN_MED_INVENTORY (read-only) - current stock, by item / place /
-- batch-expiry / cost-centre. This single table feeds several screens:
--   * shortages (QTY per item, summed over sellable places 1 + 3)
--   * stock value (QTY * AVG_COST / price)
--   * near-expiry and expired-in-warehouse (EXPIRE_DATE per batch, place 2)
-- H2O (main) live stock is MED_INVENTORY; CHAIN_MED_INVENTORY holds the live
-- Pharmacity stock (COST_CENTER 1) plus stale old H2O rows, so only CC 1 is taken
-- from it (checked 09-12 against Galaxy's item-movement screen). EXPIRE_DATE is emitted as YYYY-MM-DD
-- so it never depends on the Oracle date locale. READ ONLY + ROLLBACK; nothing
-- is ever written to the pharmacy program. Output CSV goes to the path passed as &1.
SET MARKUP CSV ON QUOTE ON
SET HEADING OFF
SET FEEDBACK OFF
SET VERIFY OFF
SET ECHO OFF
SET TERMOUT OFF
SET PAGESIZE 0
SET LINESIZE 32767
SET TRIMSPOOL ON
WHENEVER SQLERROR EXIT FAILURE ROLLBACK
SET TRANSACTION READ ONLY;
SPOOL "&1"
SELECT MEDICINE_NO,
       MEDICINE_PLACE_CODE,
       TO_CHAR(EXPIRE_DATE, 'YYYY-MM-DD') AS EXPIRE_DATE,
       QTY_TYPE,
       SER_NO,
       QTY,
       AVG_COST,
       PHARMACY_PRICE,
       PUBLIC_PRICE,
       PURCHASE_AVG,
       COST_CENTER,
       ROWIDTOCHAR(ROWID) AS RID
FROM   CHAIN_MED_INVENTORY
WHERE  COST_CENTER = 1
UNION ALL
SELECT MEDICINE_NO, MEDICINE_PLACE_CODE, TO_CHAR(EXPIRE_DATE, 'YYYY-MM-DD') AS EXPIRE_DATE, QTY_TYPE, SER_NO, QTY,
       AVG_COST, PHARMACY_PRICE, PUBLIC_PRICE, PURCHASE_AVG, 0 AS COST_CENTER, ROWIDTOCHAR(ROWID) AS RID
FROM   MED_INVENTORY;
SPOOL OFF
ROLLBACK;
EXIT
