-- Pharmacy sync: MEDICINE_CARD (read-only). Output CSV goes to the path passed as &1.
-- READ ONLY is enforced; we ROLLBACK at the end and never write to the pharmacy program.
-- PAGESIZE 0 -> no headers / no page breaks (one clean CSV body; headers are
-- supplied by the connector), so large tables never repeat a header mid-file.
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
       TRADE_NAME,
       BAR_CODE,
       MED_AGENT_NO,
       QTY,
       PHARMACY_PRICE,
       PUBLIC_PRICE,
       PRODUCT_SPEC_CODE,
       MEDICINE_CLASS_CODE,
       TAPE_NO,
       PILLS_NO
FROM   MEDICINE_CARD;
SPOOL OFF
ROLLBACK;
EXIT
