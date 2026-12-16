"""
Test fixtures with sample lab text for parser testing.

Contains clean text samples and OCR-corrupted variants from real scanned PDFs.
"""

# Clean LabCorp sample (ideal extraction - no OCR corruption)
LABCORP_CLEAN_TEXT = """
Laboratory Corporation of America
Date Collected: 05/19/2023

CBC With Differential/Platelet

Test Current Result and Flag Previous Result and Date Units Reference Interval
WBC 6.2 8.6 11/23/2022 x10E3/uL 3.4-10.8
RBC 4.85 4.66 11/23/2022 x10E6/uL 4.14-5.80
Hemoglobin 14.0 13.8 11/23/2022 g/dL 13.0-17.7
Hematocrit 41.4 40.5 11/23/2022 % 37.5-51.0
MCV 85 87 11/23/2022 fL 79-97
MCH 28.9 29.6 11/23/2022 pg 26.6-33.0
MCHC 33.8 34.1 11/23/2022 g/dL 31.5-35.7
RDW 12.2 12.5 11/23/2022 % 11.6-15.4
Platelets 225 242 11/23/2022 x10E3/uL 150-450
Neutrophils 52 55 11/23/2022 % Not Estab.
Lymphs 33 34 11/23/2022 % Not Estab.
Monocytes 11 8 11/23/2022 % Not Estab.
Eos 3 2 11/23/2022 % Not Estab.
Basos 1 1 11/23/2022 % Not Estab.
Neutrophils (Absolute) 3.2 4.7 11/23/2022 x10E3/uL 1.4-7.0
Lymphs (Absolute) 2.0 2.9 11/23/2022 x10E3/uL 0.7-3.1
Monocytes (Absolute) 0.7 0.7 11/23/2022 x10E3/uL 0.1-0.9
Eos (Absolute) 0.2 0.2 11/23/2022 x10E3/uL 0.0-0.4
Baso (Absolute) 0.1 0.1 11/23/2022 x10E3/uL 0.0-0.2
Immature Granulocytes 0 0 11/23/2022 % Not Estab.
Immature Grans (Abs) 0.0 0.0 11/23/2022 x10E3/uL 0.0-0.1

Estradiol

Test Current Result and Flag Previous Result and Date Units Reference Interval
Estradiol 18.0 <5.0 04/13/2022 pg/mL 7.6-42.6
"""

# LabCorp sample with OCR corruption (actual scanned PDF artifacts)
LABCORP_SAMPLE_WITH_OCR_ERRORS = """
Laboratory Corporation of America
Date Collected: 05/19/2023

CBC With Differential/Platelet

Test Current Result and Flag Previous Result and Date Units Reference Interval
WBC" 6.2 8.6 11/23/2022 xlOE3/uL 3.4-10.8
RBC<" 4.85 4.66 11/23/2022 xlOE6/uL 4.14-5.80
Hemoglobin" 14.0 13.8 11/23/2022 g/dL 13.0-17.7
Hematocrit" 41.4 40.5 11/23/2022 % 37.5-51.0
MCV" 85 87 11/23/2022 fL 79-97
MCH" 28.9 29.6 11/23/2022 Pg 26.6-33.0
MCHC" 33.8 34.1 11/23/2022 g/dL 31.5-35.7
RDW" 12.2 12.5 11/23/2022 % 11.6-15.4
Platelets" 225 242 11/23/2022 X10E3/UL 150-450
Neutrophils"' 52 55 11/23/2022 % Not Estab.
Lymphs" 33 34 11/23/2022 % Not Estab.
Monocytes" 11 8 11/23/2022 % Not Estab.
Eos" 3 2 11/23/2022 % Not Estab.
^asos" 1 1 11/23/2022 % Not Estab.
hleutrophils (Absolute)" 3.2 4.7 11/23/2022 xlOE3/uL 1.4-7.0
Lymphs( Absolute)" 2.0 2.9 11/23/2022 xlOE3/uL 0.7-3.1
Monocytes(Absolute)" 0.7 0.7 11/23/2022 xlOE3/uL 0.1-0.9
Eos (Absolute)" 0.2 0.2 11/23/2022 xlOE3/uL 0.0-0.4
Baso (Absolute)" 0.1 0.1 11/23/2022 xlOE3/uL 0.0-0.2
lijnmature Granulocytes"
0 0 11/23/2022 % Not Estab.
Immature Grans( Abs)" 0.0 0.0 11/23/2022 xlOE3/uL 0.0-0.1

Estradiol

Test Current Result and Flag Previous Result and Date Units Reference Interval
Estradiol" 18.0 <5.0 04/13/2022 pg/mL 7.6-42.6
"""

# Multi-line test sample (test name on one line, values on next)
LABCORP_MULTILINE_TEST = """
Laboratory Corporation of America
Date Collected: 10/15/2023

CBC With Differential/Platelet

Immature Granulocytes
0 0 11/23/2022 % Not Estab.

Hemoglobin A1c
6.5 6.2 10/01/2022 % <5.7

Vitamin D, 25-Hydroxy
45.0 38.0 09/15/2022 ng/mL 30-100
"""

# Minimal sample (< 5 tests) to trigger OCR fallback
LABCORP_MINIMAL_SAMPLE = """
Laboratory Corporation of America
Date Collected: 05/19/2023

CBC

WBC" 6.2 x10E3/uL 3.4-10.8
RBC" 4.85 x10E6/uL 4.14-5.80
Hemoglobin" 14.0 g/dL 13.0-17.7
"""

# Sample with percent symbol in test name
LABCORP_PERCENT_TEST = """
Laboratory Corporation of America
Date Collected: 08/10/2023

Testosterone Tests

% Free Testosterone 2.1 1.8 10/01/2022 % 1.5-4.2
Testosterone, Total 450 420 10/01/2022 ng/dL 264-916
"""

# Sample with special flags
LABCORP_WITH_FLAGS = """
Laboratory Corporation of America
Date Collected: 06/12/2023

Metabolic Panel

Glucose 145 High 98 05/01/2023 mg/dL 70-99
Creatinine 0.8 0.9 05/01/2023 mg/dL 0.7-1.3
BUN 18 22 High 05/01/2023 mg/dL 7-20
Sodium 142 138 Low 05/01/2023 mEq/L 136-145
"""

# Non-LabCorp sample (should NOT match LabCorp parser)
QUEST_DIAGNOSTICS_SAMPLE = """
Quest Diagnostics
Collection Date: 05/19/2023

CHOLESTEROL, TOTAL 170 Reference Range: <200 mg/dL
HDL CHOLESTEROL 45 Reference Range: >40 mg/dL
LDL CHOLESTEROL 105 Reference Range: <100 mg/dL OPTIMAL
TRIGLYCERIDES 100 Reference Range: <150 mg/dL
"""

# ============================================================
# Epic MyChart samples
# ============================================================

# Clean Epic MyChart renal panel (3 tests, sequential extraction)
EPIC_MYCHART_RENAL_PANEL = """
MyChart - licensed from Epic Systems Corporation
Collected on Apr 10, 2025
Authorizing provider: Dr. Smith
Result status: Final
Resulting lab: Main Hospital Lab

Creatinine Level
Normal range: 0.50 - 0.90 mg/dL
0.50    0.90
0.72

Blood Urea Nitrogen (BUN)
Normal range: 7 - 25 mg/dL
7    25
15

Calcium Level
Normal range: 8.5 - 10.5 mg/dL
8.5    10.5
9.4
"""

# Full 12-test panel including EGFR with "above >=90" and "Value" label
EPIC_MYCHART_FULL_PANEL = """
MyChart - licensed from Epic Systems Corporation
Collected on Apr 10, 2025
Authorizing provider: Dr. Smith
Result status: Final
Resulting lab: Main Hospital Lab

Glucose Level
Normal range: 74 - 106 mg/dL
74    106
92

Blood Urea Nitrogen (BUN)
Normal range: 7 - 25 mg/dL
7    25
15

Creatinine Level
Normal range: 0.50 - 0.90 mg/dL
0.50    0.90
0.72

EGFR
Normal range: above >=90 mL/min/1.73m2
Value
126

Sodium Level
Normal range: 136 - 145 mmol/L
136    145
140

Potassium Level
Normal range: 3.5 - 5.1 mmol/L
3.5    5.1
4.2

Chloride Level
Normal range: 98 - 106 mmol/L
98    106
102

Carbon Dioxide Level
Normal range: 20 - 29 mmol/L
20    29
24

Calcium Level
Normal range: 8.5 - 10.5 mg/dL
8.5    10.5
9.4

Protein Total
Normal range: 6.0 - 8.5 g/dL
6.0    8.5
7.1

Albumin Level
Normal range: 3.5 - 5.5 g/dL
3.5    5.5
4.3

Anion Gap
Normal range: 5 - 15 mmol/L
5    15
10
"""

# Epic MyChart with abnormal flags (values outside normal range)
EPIC_MYCHART_WITH_FLAGS = """
MyChart - licensed from Epic Systems Corporation
Collected on Jun 15, 2025
Authorizing provider: Dr. Johnson
Result status: Final
Resulting lab: Regional Medical Center

Glucose Level
Normal range: 74 - 106 mg/dL
74    106
118

Creatinine Level
Normal range: 0.50 - 0.90 mg/dL
0.50    0.90
0.42

EGFR
Normal range: above >=90 mL/min/1.73m2
Value
72

Sodium Level
Normal range: 136 - 145 mmol/L
136    145
140
"""

# Edge case: Empty PDF
EMPTY_PDF_TEXT = ""

# Edge case: PDF with no test results (just headers)
LABCORP_NO_TESTS = """
Laboratory Corporation of America
Patient: John Doe
DOB: 01/15/1980
Date Collected: 05/19/2023
Ordering Physician: Dr. Smith

This report contains no test results.
Please contact the lab for more information.
"""

# Real-world comprehensive sample (all types of corruption)
LABCORP_COMPREHENSIVE_CORRUPTED = """
Laboratory Corporation of America
Date Collected: 05/19/2023

CBC With Differential/Platelet

Test Current Result and Flag Previous Result and Date Units Reference Interval
WBC" 6.2 8.6 11/23/2022 xlOE3/uL 3.4-10.8
RBC<" 4.85 4.66 11/23/2022 xlOE6/uL 4.14-5.80
Hemoglobin" 14.0 High 13.8 11/23/2022 g/dL 13.0-17.7
^asos" 1 1 11/23/2022 % Not Estab.
hleutrophils (Absolute)" 3.2 4.7 11/23/2022 xlOE3/uL 1.4-7.0
lijnmature Granulocytes"
0 0 11/23/2022 % Not Estab.
% Free Testosterone 2.1 1.8 10/01/2022 % 1.5-4.2
"""


# Synlab (Germany) "Labor-Bericht", as pdfplumber extracts it. Layout taken
# from a real 2025 report; patient, practice and every result are made up.
# Covers: wrapped descriptions ("(RDW)", eGFR unit split over two lines),
# "+" flags, a hint block, a "<" result, and a row repeated after a page break.
SYNLAB_REPORT_TEXT = """
Laborwerte von Dr. med. Erika Musterfrau
Musterstr. 1, 12345 Musterstadt
Max Mustermann, geb. am 01.01.1980
Tel.: 01234 56789
E-Mail:
Labor-Bericht 1234567890 vom 15.03.2025 - Endbefund
Synlab
Test Beschreibung +/- Ergebnis Einheit Normalwert
-
CRP C-reak.Protein <0.15 mg/dl <0.50
FOLS Folsäure 8.4 ng/ml >5.38
VITB12 Vitamin B 12 412 pg/ml 211-911
Hinweise: Bei Vitamin B12-Spiegeln zwischen 150-350 pg/ml
ist die Bestimmung von Holotranscobalamin im
Serum ratsam.
VITDE Vitamin D3 (25-OH) 27.9 ng/ml 20.0-70.0
Seite 1
Laborwerte von Dr. med. Erika Musterfrau
LG-Bericht 1234567890 vom 15.03.2025 - Endbefund
Synlab
Test Beschreibung +/- Ergebnis Einheit Normalwert
-
KBBX Kleines Blutbild
LEUK Leukozyten 6.40 10^9/l 3.90-10.2
ERY Erythrozyten 4.71 10^12/l 4.30-5.75
HB Hämoglobin 14.2 g/dl 13.5-17.2
HK Hämatokrit 42.8 % 39.5-50.5
MCV MCV 90.1 fl 80.0-99.0
MCH MCH 30.2 pg 27.0-33.5
MCHC MCHC 33.4 g/dl 31.5-36.0
THROM Thrombozyten 248 10^9/l 150-370
ERYVB Ery. Verteilungsbreite 12.8 % 11.5-14.7
(RDW)
GOT GOT(AST) 28.0 U/l <50.0
GPT GPT (ALT) + 55.0 U/l <50.0
GGT g-GT 34.0 U/l <60.0
GLUN Glukose 91 mg/dl 60.0-100
CHOL Cholesterin + 231 mg/dl <200
HDL HDL-Cholesterin 58.0 mg/dl 40.0-90.0
CHQ Chol./HDL-Quotient 3.98 kA <5.00
LDL LDL-Cholesterin + 152 mg/dl <115
Hinweise: Referenz- bzw. Zielwerte nach Riskokategorie
niedriges CV Risiko Zielwert < 116
moderates CV Risiko Zielwert < 100
NHDL Non-HDL-Cholesterin + 173 mg/dl <145
KREA Kreatinin 0.88 mg/dl 0.67-1.17
CKDEPI eGFR nach 104 ml/min/1,7 >60
CKD-EPI-Formel 3m? KOF
HST Harnstoff 29.0 mg/dl 19.0-44.0
Seite 1
HST Harnstoff 29.0 mg/dl 19.0-44.0
Laborwerte von Dr. med. Erika Musterfrau
CA Calcium 2.32 mmol/l 2.10-2.55
K Kalium 4.20 mmol/l 3.50-5.10
FE Eisen 19.4 µmol/l 12.5-32.2
TSH TSH basal 1.42 µU/ml 0.30-4.00
Seite 2
"""

# Older Synlab layout (2023): counts per microliter, "G/l" platelets, a "-"
# (low) flag, tiered ranges over several lines, results printed on the line
# below their test, and qualitative serology. All values are made up.
SYNLAB_REPORT_2023_TEXT = """
Labor-Bericht vom 24.06.2023 - Endbefund
Synlab
Test Beschreibung +/- Ergebnis Einheit Normalwert
KBBM Kleines Blutbild mit Thromboz.(EDTA)
ERY Erythrozyten 4.90 Mio./µl 4.30 - 5.75
LEU Leukozyten 5120 n/µl 3900 - 10200
THR Thrombozyten 241 G/l 150 - 370
GLS Nüchtern-Glucose - 66 mg/dl 70 - 100
HDL HDL-Chol. 64 mg/dl progn.günstig: > 60
Risiko erhöht: < 40
LDLD LDL-Chol. direkt 121 mg/dl optimal: < 100
fast optimal: 100 - 129
grenzw. erhöht: 130 - 159
NA Natrium 141 mmol/l 136 - 145
GFRKM GFR (MDRD-F.kurz,m) 97,5 ml/min/1.7 > 60
LDLHDL LDL/HDL - Index: 1.9 kA < 3
CRP CRP quantitativ
< 0.3 mg/dl < 0.5
AKBELE Beleg(Parietal-)zell-AK 4.8 U/ml < 20
AKIN AK gegen Intrinsicfaktor
<1.5 U/ml < 20
HBS. HBs-Antigen
positiv
HEPC Anti-HCV nicht nachweisbar
NEUP Neutrophile 58.2 % 40.0 - 75.0
NEUA Neutrophile absolut 2.98 G/l 1.80 - 7.70
"""

# Synthetic text in the layout of a LabCorp "Patient Report" PDF (values invented).
# Rows carry a zero-padded footnote marker ("01", an index into the Performing
# Labs legend) except some that do not; a two-digit current result such as
# "eGFR 88" has no marker. First-time results have no previous result or date.
LABCORP_PATIENT_REPORT_TEXT = """
Patient Report
Date Collected: 03/14/2025 Date Received: 03/14/2025 Fasting: No
Comp. Metabolic Panel (14)
Test Current Result and Flag Previous Result and Date Units Reference Interval
Glucose 01 91 118 02/20/2024 mg/dL 70-99
Creatinine01 0.95 0.91 02/20/2024 mg/dL 0.76-1.27
eGFR 88 84 02/20/2024 mL/min/1.73 >59
BUN/Creatinine Ratio 14 15 02/20/2024 10-24
Sodium 01 141 140 02/20/2024 mmol/L 134-144
Alkaline Phosphatase 01 104 90* 02/20/2024 IU/L 47-123
* Previous Reference Interval: (Alkaline Phosphatase: 44-121 IU/L)
Lipid Panel w/ Chol/HDL Ratio
Test Current Result and Flag Previous Result and Date Units Reference Interval
VLDL Cholesterol Cal 21 30 02/20/2024 mg/dL 5-40
LDL Chol Calc (NIH) 79 85 02/20/2024 mg/dL 0-99
T. Chol/HDL Ratio 2.6 3.4 09/30/2021 ratio 0.0-5.0
Please Note: 01
T. Chol/HDL Ratio
Men Women
1/2 Avg.Risk 3.4 3.3
Avg.Risk 5.0 4.4
2X Avg.Risk 9.6 7.1
3X Avg.Risk 23.4 11.0
Albumin/Creatinine Ratio,Urine
Test Current Result and Flag Previous Result and Date Units Reference Interval
Creatinine, Urine01 68.2 mg/dL Not Estab.
Albumin/Creatinine Ratio,Urine (Cont.)
Albumin, Urine 01 <3.0 ug/mL Not Estab.
Alb/Creat Ratio <4 mg/g creat 0-29
Normal: 0 - 29
Moderately increased: 30 - 300
Severely increased: >300
Lamotrigine (Lamictal), Serum
Test Current Result and Flag Previous Result and Date Units Reference Interval
Lamotrigine, Serum 01 4.1 ug/mL 2.0-20.0
Detection Limit = 1.0
Performing Labs
01: BN - Labcorp Burlington
"""

# Anonymized copy of a real four-page LabCorp "Patient Report" PDF (text layer
# as extracted natively). The layout is kept as printed, including what tripped
# up the parser: footnote markers on most rows but not all ("Globulin", "eGFR"),
# a marker glued to the name ("Creatinine01"), two-digit results next to
# two-digit previous results, first-time results with no previous result or date,
# "<" results, the section repeated under "(Cont.)", page headers and footers,
# and the "Historical Results & Insights" pages, whose numbers are not results.
# Everything identifying is replaced (patient, physician, IDs, phone numbers,
# addresses, dates) and the values are changed but stay in range and keep their
# shape. Every previous result differs from its current result.
LABCORP_PATIENT_REPORT_FOUR_PAGES_TEXT = """Sample, Patient 01/01/1970 Patient Report
DOB:
Patient ID: 0000 Age: 55 Account Number: 00000000
Specimen ID: 000-000-0000-0 Sex: Female Ordering Physician: A DOCTOR
Date Collected: 06/10/2025 Date Received: 06/10/2025 Date Reported: 06/11/2025 Fasting: No
Ordered Items: Comp. Metabolic Panel (14); Lipid Panel w/ Chol/HDL Ratio; Albumin/Creatinine Ratio,Urine; Lamotrigine
(Lamictal), Serum; Drawing Fee
Date Collected: 06/10/2025
Comp. Metabolic Panel (14)
Test Current Result and Flag Previous Result and Date Units Reference Interval
Glucose 01 92 118 05/21/2024 mg/dL 70-99
BUN 01 16 15 05/21/2024 mg/dL 8-27
Creatinine01 1.04 1.12 05/21/2024 mg/dL 0.76-1.27
eGFR 81 78 05/21/2024 mL/min/1.73 >59
BUN/Creatinine Ratio 15 13 05/21/2024 10-24
Sodium 01 141 138 05/21/2024 mmol/L 134-144
Potassium 01 4.3 4.7 05/21/2024 mmol/L 3.5-5.2
Chloride 01 103 100 05/21/2024 mmol/L 96-106
Carbon Dioxide, Total 01 24 27 05/21/2024 mmol/L 20-29
Calcium 01 9.4 9.2 05/21/2024 mg/dL 8.6-10.2
Protein, Total 01 6.9 6.6 05/21/2024 g/dL 6.0-8.5
Albumin 01 4.2 4.4 05/21/2024 g/dL 3.9-4.9
Globulin, Total 2.7 2.2 05/21/2024 g/dL 1.5-4.5
Bilirubin, Total 01 0.4 0.7 05/21/2024 mg/dL 0.0-1.2
Alkaline Phosphatase 01 108 86* 05/21/2024 IU/L 47-123
AST (SGOT) 01 27 31 05/21/2024 IU/L 0-40
ALT (SGPT) 01 29 58 05/21/2024 IU/L 0-44
* Previous Reference Interval: (Alkaline Phosphatase: 44-121 IU/L)
Lipid Panel w/ Chol/HDL Ratio
Test Current Result and Flag Previous Result and Date Units Reference Interval
Cholesterol, Total 01 172 168 05/21/2024 mg/dL 100-199
Triglycerides 01 112 148 05/21/2024 mg/dL 0-149
HDL Cholesterol 01 58 52 05/21/2024 mg/dL >39
VLDL Cholesterol Cal 22 29 05/21/2024 mg/dL 5-40
LDL Chol Calc (NIH) 92 87 05/21/2024 mg/dL 0-99
T. Chol/HDL Ratio 3.0 3.6 10/14/2021 ratio 0.0-5.0
Please Note: 01
T. Chol/HDL Ratio
Men Women
1/2 Avg.Risk 3.4 3.3
Avg.Risk 5.0 4.4
2X Avg.Risk 9.6 7.1
3X Avg.Risk 23.4 11.0
Albumin/Creatinine Ratio,Urine
Test Current Result and Flag Previous Result and Date Units Reference Interval
Creatinine, Urine01 84.3 mg/dL Not Estab.
Date Created and Stored 06/15/25 1200 ET Duplicate Final Report Page 1 of 4
©2025 Laboratory Corporation of America® Holdings This document contains private and confidential health information protected by state and federal law.
All Rights Reserved - Enterprise Report Version 2.00 If you have received this document in error please call 800-762-4344
Sample, Patient 01/01/1970 Patient Report
DOB:
Patient ID: 0000 Age: 55 Account Number: 00000000
Specimen ID: 000-000-0000-0 Sex: Female Ordering Physician: A DOCTOR
Date Collected: 06/10/2025
Albumin/Creatinine Ratio,Urine (Cont.)
Albumin, Urine 01 <3.0 ug/mL Not Estab.
Alb/Creat Ratio <4 mg/g creat 0-29
Normal: 0 - 29
Moderately increased: 30 - 300
Severely increased: >300
Lamotrigine (Lamictal), Serum
Test Current Result and Flag Previous Result and Date Units Reference Interval
Lamotrigine, Serum 01 5.6 ug/mL 2.0-20.0
Detection Limit = 1.0
Previous Result
The Previous Result is listed for the most recent test performed by Labcorp in the past 5 years where there is sufficient patient demographic data to
match the result to the patient. Results from certain tests are excluded from the Previous Result display.
Icon Legend
Out of Reference Range Critical or Alert
Performing Labs
01: BN - Labcorp Burlington, 1447 York Court, Burlington, NC 27215-3361 Dir: A Director, MD
For inquiries, the physician may contact Branch: 800-762-4344 Lab: 800-762-4344
Patient Details Physician Details Specimen Details
Sample, Patient A DOCTOR Specimen ID: 000-000-0000-0
100 EXAMPLE STREET, ANYTOWN, NC, 00000 Example Medical Group Control ID: 000000000000
200 Example Road Ste100, Anytown, NC, 00000 Alternate Control Number: 000000000000
Date Collected: 06/10/2025 0900 Local
Phone: 555-0100
Date Received: 06/10/2025 0000 ET
Date of Birth: 01/01/1970 Phone: 555-0101
Date Entered: 06/10/2025 1100 ET
Age: 55 Account Number: 00000000
Date Reported: 06/11/2025 1400 ET
Sex: Female Physician ID:
Patient ID: 0000 NPI: 0000000000
Alternate Patient ID: 0000
Date Created and Stored 06/15/25 1200 ET Duplicate Final Report Page 2 of 4
©2025 Laboratory Corporation of America® Holdings This document contains private and confidential health information protected by state and federal law.
All Rights Reserved - Enterprise Report Version 2.00 If you have received this document in error please call 800-762-4344
Sample, Patient 01/01/1970 Patient Report
DOB:
Patient ID: 0000 Age: 55 Account Number: 00000000
Specimen ID: 000-000-0000-0 Sex: Female Ordering Physician: A DOCTOR
Historical Results & Insights
Labcorp offers historical lab results data with easy-to-interpret visualizations to provide a more complete picture of a patient’slab history and improve patient care.
Creatinine eGFR
Current Result: 1.04 mg/dL Current Result: 81 mL/min/1.73
1.12 93
1.08
89
0.99 85
0.96
81
0.93
Oct
14,
2021
Nov
3,
2022
May
21,
2024
Jun
10,
2025
Nov
3,
2022
May
21,
2024
Jun
10,
2025
Reference Interval: 0.76-1.27mg/dL Reference Interval: >59 mL/min/1.73
ALT (SGPT)
Current Result: 29 IU/L
58†
46†
41
41
33 29
Oct
14,
2021
Nov
3,
2022
May
21,
2024
Jun
10,
2025
Reference Interval: 0-44 IU/L
† Fasting
Date Created and Stored 06/15/25 1200 ET Duplicate Final Report Page 3 of 4
©2025 Laboratory Corporation of America® Holdings This document contains private and confidential health information protected by state and federal law.
All Rights Reserved - Enterprise Report Version 2.00 If you have received this document in error please call 800-762-4344
Sample, Patient 01/01/1970 Patient Report
DOB:
Patient ID: 0000 Age: 55 Account Number: 00000000
Specimen ID: 000-000-0000-0 Sex: Female Ordering Physician: A DOCTOR
Cardiovascular Tests
Total
Date Chol. TG HDL-C VLDL LDL-C
06/10/2025 172 112 58 22 92
05/21/2024† 168 148 52 29 87
11/03/2022† 181 131 63 26 92
08/17/2022 176 190 61 38 77
10/14/2021 198 180 59 36 103
Ref. Interval 100-199 0-149 >39 5-40 0-99
Units mg/dL mg/dL mg/dL mg/dL mg/dL
† Fasting
Date Created and Stored 06/15/25 1200 ET Duplicate Final Report Page 4 of 4
©2025 Laboratory Corporation of America® Holdings This document contains private and confidential health information protected by state and federal law.
All Rights Reserved - Enterprise Report Version 2.00 If you have received this document in error please call 800-762-4344
"""

# Anonymized copy of a real two-page LabCorp "Patient Report" PDF whose results
# are followed by the lab's own commentary paragraphs. Some of that commentary
# holds a number and a unit ("PSA value 0.2 ng/mL or greater followed by ...")
# and must not be read as a result row. Patient, physician, IDs, phone numbers,
# addresses and dates are replaced and the values are changed.
LABCORP_PATIENT_REPORT_WITH_COMMENTS_TEXT = """Sample, Patient 01/01/1970 Patient Report
DOB:
Patient ID: 0000 Age: 55 Account Number: 00000000
Specimen ID: 000-000-0000-0 Sex: Male Ordering Physician: A DOCTOR
Date Collected: 09/16/2025 Date Received: 09/16/2025 Date Reported: 09/17/2025 Fasting: Not Given
Ordered Items: Testosterone; Estradiol; Prostate-Specific Ag; Hematocrit
General Comments & Additional Information
Clinical Info: patient@example.com
Date Collected: 09/16/2025
Testosterone
Test Current Result and Flag Previous Result and Date Units Reference Interval
Testosterone 01 588 541 03/11/2025 ng/dL 264-916
Adult male reference interval is based on a population of
healthy nonobese males (BMI <30) between 19 and 39 years old.
Travison, et.al. JCEM 2017,102;1161-1173. PMID: 28324103.
Estradiol
Test Current Result and Flag Previous Result and Date Units Reference Interval
Estradiol 01 18.4 16.2 09/10/2024 pg/mL 7.6-42.6
Roche ECLIA methodology
Prostate-Specific Ag
Test Current Result and Flag Previous Result and Date Units Reference Interval
Prostate Specific Ag 01 2.3 1.8 03/05/2024 ng/mL 0.0-4.0
Roche ECLIA methodology.
According to the American Urological Association, Serum PSA should
decrease and remain at undetectable levels after radical
prostatectomy. The AUA defines biochemical recurrence as an initial
PSA value 0.2 ng/mL or greater followed by a subsequent confirmatory
PSA value 0.2 ng/mL or greater.
Values obtained with different assay methods or kits cannot be used
interchangeably. Results cannot be interpreted as absolute evidence
of the presence or absence of malignant disease.
Hematocrit
Test Current Result and Flag Previous Result and Date Units Reference Interval
Hematocrit 01 44.1 43.2 03/11/2025 % 37.5-51.0
Previous Result
The Previous Result is listed for the most recent test performed by Labcorp in the past 5 years where there is sufficient patient demographic data to
match the result to the patient. Results from certain tests are excluded from the Previous Result display.
Icon Legend
Out of Reference Range Critical or Alert
Performing Labs
01: BN - Labcorp Burlington, 1447 York Court, Burlington, NC 27215-3361 Dir: A Director, MD
For inquiries, the physician may contact Branch: 800-762-4344 Lab: 800-762-4344
Date Created and Stored 09/20/25 1200 ET Final Report Page 1 of 2
©2025 Laboratory Corporation of America® Holdings This document contains private and confidential health information protected by state and federal law.
All Rights Reserved - Enterprise Report Version 2.00 If you have received this document in error please call 800-762-4344
Sample, Patient 01/01/1970 Patient Report
DOB:
Patient ID: 0000 Age: 55 Account Number: 00000000
Specimen ID: 000-000-0000-0 Sex: Male Ordering Physician: A DOCTOR
Patient Details Physician Details Specimen Details
Sample, Patient A DOCTOR Specimen ID: 000-000-0000-0
100 Example Street, Anytown, NC, 00000 Example Urology Group Control ID: 000000000000
200 Example Road Ste 100, Anytown, NC, Alternate Control Number: 000000000000
00000 Date Collected: 09/16/2025 0900 Local
Phone: 555-0102
Date Received: 09/16/2025 0000 ET
Date of Birth: 01/01/1970
Date Entered: 09/16/2025 2100 ET
Age: 55 Phone: 555-0103
Date Reported: 09/17/2025 0400 ET
Sex: Male Account Number: 00000000
Patient ID: 0000 Physician ID:
Alternate Patient ID: 0000 NPI: 0000000000
Date Created and Stored 09/20/25 1200 ET Final Report Page 2 of 2
©2025 Laboratory Corporation of America® Holdings This document contains private and confidential health information protected by state and federal law.
All Rights Reserved - Enterprise Report Version 2.00 If you have received this document in error please call 800-762-4344
"""
