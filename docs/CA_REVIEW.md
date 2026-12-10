# GST Engine: CA Review Sheet

Ye file CA (Chartered Accountant) ko dikhane ke liye hai. Engine ka code:
`app/services/gst_engine.py`. Har rule ka source code ke upar bhi likha hai.

**Status ka matlab**
- **Confirmed**: kisi rule ya official document mein padha gaya
- **Design choice**: ye hamara tay kiya hua tareeka hai, kisi rule se nahi liya gaya. **CA se confirm karna zaroori.**
- **Verify**: yaadasht ya aam practice par based, ek baar pakka karna hai

Ye document legal advice nahi hai. Asli customers ke saath live jaane se pehle isse CA se
review karwana zaroori hai.

## 1. Rules aur unka status

| # | Rule jo engine follow karta hai | Source | Status |
|---|---|---|---|
| 1 | Taxable value discount ke **baad** nikalti hai (jo discount invoice par likha ho) | Rule 46(k); CGST Act Sec 15(3)(a) | Confirmed |
| 2 | Invoice number 16 character se zyada nahi, saal mein unique (Step 2D) | Rule 46(b); Rule 49 | Confirmed |
| 3 | GSTIN ka structure: 2 state + 10 PAN + 2 entity + 1 checksum | Rule 10 | Confirmed |
| 4 | Invoice par rate aur tax ki raashi, aur inter-state mein place of supply | Rule 46(k), (l), (m) | Confirmed |
| 5 | Goods ke saath unit (UQC code) | Rule 46 | Confirmed |
| 6 | Composition scheme wala bina tax ka Bill of Supply deta hai | Rule 5(1)(f) | Confirmed (engine ka `charge_tax=False`) |
| 7 | Tax-inclusive price ka formula: tax = value x rate / (100 + rate) (abhi bana nahi, baad mein) | Rule 35 | Confirmed |
| 8 | Poore invoice ka discount lines mein **proportion se baanta jata hai** (largest remainder method) | Hamara design | **Design choice** |
| 9 | Tax **har line par** nikalta hai, aur invoice ka total in rounded lines ka jod hai | Hamara design | **Design choice** |
| 10 | Rounding **half-up** (0.5 paisa ya zyada upar) | Hamara design | **Design choice** |
| 11 | Intra-state mein CGST aur SGST **alag-alag** round hote hain (isliye hamesha barabar), jod seedhe total tax round karne se 1 paisa alag ho sakta hai | Hamara design | **Design choice** |
| 12 | Grand total **nearest rupee** tak, fark alag "Round off" line mein | Hamara design | **Design choice** |
| 13 | Extra charges (shipping, packing) **taxable**, har ek ki apni GST rate, un par discount nahi | Hamara design | **Design choice** |
| 14 | Place of supply = **customer ka state**. Same state to CGST+SGST, alag to IGST | Aam practice | Verify |
| 15 | Bina legislature wale Union Territories (Chandigarh, DNH&DD, Lakshadweep, A&N, Ladakh) mein SGST ki jagah **UTGST** label | UTGST Act | Verify |
| 16 | GST rates: 0, 5, 18, 40 (standard) aur 3, 1.5, 0.25 (special). 12% aur 28% hata diye gaye | 56th GST Council, 22 Sept 2025 se | Verify (rates badalti rehti hain) |
| 17 | Sirf wo discount maana jata hai jo invoice par likha ho. Baad ka discount credit note se (Phase 4) | Sec 15(3)(a), (b); CBIC circulars | Confirmed (credit note abhi nahi bana) |

## 2. CA se poochhne wale sawal

1. **Rounding (rules 9, 10, 11):** kya har line par tax round karna aur total unka jod lena theek hai? Ya poore invoice (rate-wise) par karna chahiye?
2. **Intra-state tax (rule 11):** CGST aur SGST alag round hone se 1 paisa ka fark aa sakta hai (jaise 11,254.50 par 18%: seedhe 2,025.81, alag-alag 2,025.82). Kya ye theek hai?
3. **Round-off (rule 12):** kya grand total ko nearest rupee tak round karke alag line dikhana theek hai?
4. **Extra charges (rule 13):** freight/packing par kaun si GST rate lagni chahiye, jab invoice mein alag-alag rate ke items hon (composite ya mixed supply)?
5. **Discount ka baantna (rule 8):** mixed-rate invoice par poore discount ko lines mein proportion se baantna theek hai?
6. **Place of supply (rule 14):** goods aur services ke liye kab customer ke state se alag ho sakta hai (jaise delivery kisi aur state mein)?
7. **UTGST (rule 15):** kya label wali list (04, 26, 31, 35, 38) sahi hai?
8. **HSN ke digits:** mere turnover ke hisaab se invoice par HSN/SAC kitne digit likhna zaroori hai?
9. **Unregistered customer, 50,000 se zyada:** Rule 46 ke hisaab se customer ka naam, pata aur state zaroori hai. Kya aur kuch chahiye?
10. **Composition / Bill of Supply:** wording kya honi chahiye (Rule 49)?
11. **Invoice number series:** `PREFIX/26-27/0001` format (16 character ke andar) theek hai?

## 3. Jo abhi nahi hai

Reverse charge, composition scheme ka setting, cess, export aur SEZ, bill-to / ship-to alag state,
tax-inclusive pricing, credit/debit notes, e-invoice.

## 4. Sources

- CGST Rules, 2017 (CBIC): https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/documents/Central_Goods_and_Services_Tax_Rules__2017_26-December-2022.html
- Rule 46 (Tax invoice), CBIC: https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/active/chapter6/rule46_v1.00.html
- CBIC Circular 186 (discount aur value of supply): https://cbic-gst.gov.in/pdf/circular-186.pdf
- GST Council Circular 212/06/2024 (post-sale discount): https://gstcouncil.gov.in/sites/default/files/2024-09/circular-no-212-06-2024.pdf


## 5. Invoice numbering (Step 2D)

| # | Rule jo numbering follow karti hai | Source | Status |
|---|---|---|---|
| 18 | Number `PREFIX/26-27/0001`, 16 character se zyada nahi, saal mein unique | Rule 46(b) | Confirmed |
| 19 | Prefix adhiktam 5 character, sequence adhiktam 4 digit (9999), sab prefixes ke liye. Bhar jaye to prefix badalna padta hai (nayi series) | Hamara design | **Design choice** |
| 20 | Financial year 1 April se 31 March, **invoice ki date** se tay hota hai | Hamara design | **Design choice** |
| 21 | Har saal April mein series 0001 se dobara | Rule 46(b) ("unique for a financial year") | Verify |
| 22 | Prefix badalne par nayi series 0001 se shuru, purani apni jagah chalti rehti hai | Rule 46(b) ("one or multiple series") | Verify |
| 23 | Number gap-free: invoice save na ho to number kisi ko nahi milta | Rule 46(b) ("consecutive") | Verify |

**CA se poochhne wale sawal (numbering)**

12. Purani date (pichhle financial year) ka invoice banaya jaye to wo usi saal ki series mein jata hai. Kya ye theek hai, ya purani date par invoice banana roka jaye?
13. Mere paas 9999 se zyada invoice ek saal mein ho sakte hain. Kya multiple series (alag prefix) ka tareeka theek hai?
14. Prefix badalna saal ke beech mein theek hai, ya saal bhar ek hi prefix rakhna chahiye?


## 6. Invoices (Step 2E-1)

| # | Rule jo invoice follow karta hai | Source | Status |
|---|---|---|---|
| 24 | Issue hone par invoice par customer aur supplier ki details us din ki tasveer (snapshot) ke roop mein lock ho jati hain | Rule 46(a), (d) | Verify |
| 25 | Unregistered customer ko 50,000 ya zyada ke taxable value ka invoice ho to customer ka pata zaroori (nahi to issue nahi hota) | Rule 46(e) | Confirmed (rule padha), threshold ki raashi CA se verify |
| 26 | Jis business ke paas GSTIN nahi, uske invoice par tax nahi lagta (Bill of Supply) | Rule 49 | Verify |
| 27 | Issue hua invoice badla nahi ja sakta. Galti ho to credit note (Phase 4) | Aam practice | **Design choice** |
| 28 | Cancel kiya hua invoice ka number bana rehta hai, kaaran likha jata hai, aur number dobara kisi ko nahi milta | Hamara design | **Design choice** |
| 29 | Invoice ki date future ki nahi ho sakti. Purani date issue karne par us date ke financial year ki series mein jata hai | Hamara design | **Design choice** |
| 30 | Place of supply = customer ka state (alag delivery state abhi nahi) | Aam practice | Verify |

**CA se poochhne wale sawal (invoices)**

15. Cancel kab tak allowed hai (GSTR-1 file hone ke baad bhi)? Cancel ke baad kya karna chahiye (credit note ya naya invoice)?
16. 50,000 wali seema taxable value par hai ya invoice ke kul value par?
17. Customer ka naam aur pata ke alawa Rule 46(e) mein aur kya zaroori hai (delivery ka pata)?
18. Free plan ka "mahine mein 5 invoices" hamari product ki seema hai, GST ki nahi. Isse kisi compliance par asar to nahi padega?