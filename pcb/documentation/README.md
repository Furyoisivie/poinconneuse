# Documentation des composants

Inventaire des fiches techniques de la carte `PCB_Poinconneuse`, établi à partir de la nomenclature du schéma (204 composants) et des liens de la bibliothèque KiCad. Mis à jour le 16/12/2026 (soir : troisième axe supprimé, port USB-C de programmation ajouté).

KiCad ne stocke pas les fiches techniques sur le disque : ses symboles ne contiennent qu'un lien. Les PDF sont rangés dans ce dossier.

| État | Fichiers |
|---|---|
| Fiche présente dans ce dossier | 23 |
| Fiche encore manquante | 8 |
| Composants génériques sans référence fabricant (lignes de nomenclature) | 50 |

## Fiches présentes

| Fichier | Composants | Référence | Source | Remarque |
|---|---|---|---|---|
| `Littelfuse-TVS-Diode-SMBJ-Datasheet.pdf` | D1 | SMBJ15A | <https://www.littelfuse.com/products/tvs-diodes/surface-mount/smbj> |  |
| `BZT52C.pdf` | D2 | BZT52C12 | <https://www.diodes.com/assets/Datasheets/ds18004.pdf> |  |
| `BAT54S.pdf` | D701, D711, D721, D731, D741 … (8 au total) | BAT54S | <https://www.diodes.com/assets/Datasheets/BAT54_A_C_S.pdf> |  |
| `SS34.pdf` | D801, D811, D821 | SS34 | <https://www.vishay.com/docs/88751/ss32.pdf> | série SS32 à SS36 |
| `3568-742601.pdf` | F1 | Keystone 3568 + fusible ATM 5A | <https://www.mouser.com/datasheet/2/215/3568-742601.pdf> | plan du porte-fusible ; le fusible ATM 5 A lui-même n'a pas de référence |
| `MF-NSMF.pdf` | F601 | Bourns MF-NSMF010-2 | <https://www.bourns.com/docs/Product-Datasheets/mf-nsmf.pdf> |  |
| `ihlp3232dz-11.pdf` | L1 | IHLP3232DZER3R3M11 | <https://www.vishay.com/docs/34313/ihlp3232dz11.pdf> |  |
| `AOD4185.pdf` | Q1 | AOD4185 | <https://www.aosmd.com/res/datasheets/AOD4185.pdf> |  |
| `CSD17578Q5A.pdf` | Q2 | CSD17578Q5A | <https://www.ti.com/lit/ds/symlink/csd17578q5a.pdf> |  |
| `2N7002.pdf` | Q101 | 2N7002 | <https://www.onsemi.com/download/data-sheet/pdf/nds7002a-d.pdf> | fiche commune 2N7000/2N7002/NDS7002A |
| `AO3400A.pdf` | Q801, Q811, Q821 | AO3400A | <https://www.aosmd.com/res/datasheets/AO3400A.pdf> |  |
| `RPi4_fiche.pdf` | RPI1 | Raspberry Pi 4 B | <https://datasheets.raspberrypi.com/rpi4/raspberry-pi-4-datasheet.pdf> | fiche technique (alimentation, GPIO) |
| `RPi4_plan_mecanique.pdf` | RPI1 | Raspberry Pi 4 B | <https://datasheets.raspberrypi.com/rpi4/raspberry-pi-4-mechanical-drawing.pdf> | plan mécanique (trous, encombrement) |
| `Littelfuse-CK-Slide-OS-Series-Datasheet.pdf` | SW1 | OS102011MS2QN1 | <https://www.ckswitches.com/media/1428/os.pdf> |  |
| `TPS56637.pdf` | U1 | TPS56637RPAR | <https://www.ti.com/lit/ds/symlink/tps56637.pdf> |  |
| `LM74700-Q1.pdf` | U2 | LM74700QDBVRQ1 | <https://www.ti.com/lit/ds/symlink/lm74700-q1.pdf> |  |
| `AP2112.pdf` | U3 | AP2112K-3.3TRG1 | <https://www.diodes.com/assets/Datasheets/AP2112.pdf> |  |
| `STM32G431CB.pdf` | U101 | STM32G431CBT6 | <https://www.st.com/resource/en/datasheet/stm32g431cb.pdf> |  |
| `CAT24C32.pdf` | U102 | CAT24C32WI-GT3 | <https://www.onsemi.com/download/data-sheet/pdf/cat24c32-d.pdf> | **Lien KiCad faux** : il pointe vers le 24LC32A de Microchip |
| `TMC2209_datasheet_rev1.09.pdf` | U301, U401 | TMC2209-LA-T | <https://www.analog.com/media/en/technical-documentation/data-sheets/TMC2209_datasheet_rev1.09.pdf> |  |
| `SN74LVC1G32.pdf` | U302, U402 | SN74LVC1G32DBVR | <https://www.ti.com/lit/ds/symlink/sn74lvc1g32.pdf> | **Lien KiCad faux** : il pointe vers un guide de sélection TI |
| `SN74LVC1G17.pdf` | U601 | SN74LVC1G17DBVR | <https://www.ti.com/lit/ds/symlink/sn74lvc1g17.pdf> |  |
| `ABLS.pdf` | Y101 | ABLS-8.000MHZ-B4-T | <https://abracon.com/Resonators/abls.pdf> |  |

## Fiches encore manquantes

Ces sites refusent les téléchargements automatiques. Pour compléter, enregistre le PDF dans ce dossier. Sans elles, l'analyse s'appuie sur les valeurs publiées par le fabricant sur sa page produit, et le signale.

| Fichier attendu | Composants | Référence | Lien | Remarque |
|---|---|---|---|---|
| `GRM32ER71E226KE15L.pdf` | C8, C9, C10 | GRM32ER71E226KE15L | <https://pim.murata.com/en-us/pim/details/?partNum=GRM32ER71E226KE15L> | page produit Murata ; utile pour la perte de capacité sous 5 V |
| `BLM18PG221SN1D.pdf` | FB101 | BLM18PG221SN1D | <https://pim.murata.com/en-us/pim/details/?partNum=BLM18PG221SN1D> | page produit Murata, bouton de téléchargement de la fiche |
| `Phoenix_1776508.pdf` | J1, J601 | Phoenix 1776508 | <https://www.phoenixcontact.com/fr/produits/1776508/pdf> | fiche produit générée par Phoenix Contact |
| `JST_XH.pdf` | J2 ; J301, J401 ; J602 ; J701, J711, J721, J731, J741 … (8 au total) | B2B-XH-A | <https://www.jst-mfg.com/product/pdf/eng/eXH.pdf> | même fiche pour toute la série XH |
| `JST_VH.pdf` | J603, J604 | B2P-VH | <https://www.jst-mfg.com/product/pdf/eng/eVH.pdf> |  |
| `USBLC6-2.pdf` | U103 | USBLC6-2SC6 | <https://www.st.com/resource/en/datasheet/usblc6-2.pdf> | protection ESD du port USB-C ; brochage SOT-23-6 à relire |
| `HRO_TYPE-C-31-M-12.pdf` | J103 | TYPE-C-31-M-12 | <https://www.lcsc.com/datasheet/lcsc_datasheet_1811131825_Korean-Hroparts-Elec-TYPE-C-31-M-12_C165948.pdf> | connecteur USB-C 16 broches |
| `Bourns_MF-NSMF.pdf` | F101 | MF-NSMF050 | <https://www.bourns.com/docs/Product-Datasheets/mfnsmf.pdf> | fusible réarmable 0,5 A ; résistance et temps de coupure |
| `CK_PTS810.pdf` | SW101, SW102 | PTS810SJM250SMTRLFS | page produit C&K (PTS810) | boutons BOOT0 et RESET, empreinte KiCad SW_SPST_PTS810 |

## Composants génériques

Pas de référence fabricant dans le schéma, donc pas de fiche à récupérer. Pour l'analyse, je pars de valeurs typiques et je le signale.

| Composants | Valeur | Boîtier | Remarque |
|---|---|---|---|
| C1 | 470uF 25V | CP_Elec_10x10.5 | électrolytique générique : la fiche du modèle choisi donne le courant d'ondulation et la durée de vie, utiles pour la thermique |
| C2, C5, C17, C302, C402 | 100nF 50V | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C3, C4 | 10uF 25V | C_1210_3225Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C6, C11, C12, C13 | 100nF 25V | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C7 | 100pF C0G | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C14 | 22uF 25V | C_1210_3225Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C15, C16 | 1uF 16V | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C101, C102, C103, C105, C107 … (24 au total) | 100nF | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C104 | 4.7uF 10V | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C106, C109 | 1uF 10V | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C111, C112 | 27pF | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C301, C401 | 100uF 25V | CP_Elec_6.3x7.7 | électrolytique générique : la fiche du modèle choisi donne le courant d'ondulation et la durée de vie, utiles pour la thermique |
| C303, C403 | 22nF 50V | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C304, C404 | 100nF 16V | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| C305, C405 | 2.2uF 10V | C_0603_1608Metric | condensateur générique : pas de fiche ; il faudrait fixer diélectrique (X7R/X5R/C0G) et tension pour estimer la perte de capacité |
| D3, D4, D5, D101, D802 … (7 au total) | GREEN | LED_0603_1608Metric | LED générique |
| D102 | YELLOW | LED_0603_1608Metric | LED générique |
| J101 | RPi_GPIO_2x20 | PinSocket_2x20_P2.54mm_Vertical | connecteur GPIO 2×20 (brochage : fiche Raspberry Pi 4 ci-dessous) |
| J102 | Cortex_Debug_10 | PinHeader_2x05_P1.27mm_Vertical_SMD | connecteur de débogage Cortex 10 broches (brochage standard ARM, pas de fiche utile) |
| JP101 | WP_EN | PinHeader_1x02_P2.54mm_Vertical | cavalier |
| JP601 | VCC_SENS_SEL | SolderJumper-3_P1.3mm_Open_RoundedPad1.0x1.5mm_NumberLabels | cavalier |
| R1, R102, R110, R202, R305 … (13 au total) | 10k | R_0603_1608Metric | résistance générique |
| R3 | 100k 1% | R_0603_1608Metric | résistance générique |
| R4 | 15k 1% | R_0603_1608Metric | résistance générique |
| R5, R303, R304, R403, R404 … (11 au total) | 10k | R_0603_1608Metric | résistance générique |
| R6 | 75k 1% | R_0603_1608Metric | résistance générique |
| R7 | 10k 1% | R_0603_1608Metric | résistance générique |
| R8 | 20k | R_0603_1608Metric | résistance générique |
| R9, R101, R802, R812, R822 | 100k | R_0603_1608Metric | résistance générique |
| R10, R701, R711, R721, R731 … (12 au total) | 4.7k | R_0603_1608Metric | résistance générique |
| R11 | 1.5k | R_0603_1608Metric | résistance générique |
| R12, R103, R104, R105, R201 … (17 au total) | 1k | R_0603_1608Metric | résistance générique |
| R106, R107, R801, R811, R821 | 100 | R_0603_1608Metric | résistance générique |
| R108, R109 | 3.9k | R_0603_1608Metric | résistance générique |
| R301, R302, R401, R402 | 0.11 1% 0.5W | R_2512_6332Metric | shunt générique : vérifier 0,5 W en boîtier 2512 et le coefficient de température |
| TP1 | +12V_MOT | TestPoint_Pad_D1.5mm | point de test |
| TP2 | +5V | TestPoint_Pad_D1.5mm | point de test |
| TP3 | +5V_PI | TestPoint_Pad_D1.5mm | point de test |
| TP4 | +3V3_MCU | TestPoint_Pad_D1.5mm | point de test |
| TP5 | GND | TestPoint_Keystone_5005-5009_Compact | point de test |
| TP301, TP401 | INDEX | TestPoint_Pad_D1.0mm | point de test |

## Liens erronés dans la bibliothèque KiCad

- **U102 (CAT24C32)** : le symbole `Memory_EEPROM:24LC32` renvoie à la fiche du 24LC32A de Microchip, alors que la référence choisie est le CAT24C32 d'onsemi.
- **U302, U402 (SN74LVC1G32)** : le symbole `74xGxx:74LVC1G32` renvoie à un guide de sélection TI (`scyt129e`), pas à la fiche du composant.
- **D1** : le symbole est `Diode:SMAJ15A` mais la valeur, la référence et l'empreinte sont celles du SMBJ15A (boîtier SMB). Sans conséquence électrique, mais le champ « Datasheet » du symbole renvoie au SMAJ.
- **Q1 (AOD4185)** : symbole générique `Q_PMOS_GDS` ; l'ordre des broches est à contrôler avec la fiche AOD4185.
