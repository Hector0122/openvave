"""Model names of the TANK PRO, transcribed from the printed manual ("Effects Description").

The model byte of a block (``54 + i``) is the manual's number minus 1. Checked on fw 40: AMP 0, 1,
3; DS 6; CAB 0. Other entries are transcriptions and may hold typos.
"""

DS = (
    "CT-D805F-OD", "CT-TS9-OD", "CT-BOGIE-OD", "CT-5150-DS", "CT-BERZEK-OD", "CT-BKRFAT-BST",
    "CT-BOSS-OD", "CT-CHGPRE-DS", "CT-DST3F-DS", "CT-HFAT-FZ", "CT-IBZPENTA-DS", "CT-MFAT-FZ",
    "CT-OD10-OD", "CT-TS8F3-OD", "BOS-MT-1", "BOS-MT-2", "IB-TS8", "BOS-DS1", "BOS-DS2", "M-OD",
    "M-DS", "M-TS1", "M-TS2", "M-SUPA-1", "M-SUPA-2", "Pro-RAT", "Pro-RAT-BST", "JHS-AT",
    "JHS-AT-LIMIT", "M-BLUES-OD",
)  # fmt: skip

AMP = (
    "CT-RJ20-CL", "CT-JIMI1-OD", "CT-RH30-OD", "CT-RAND666-DS", "CT-MPRO51-CL", "CT-CL30-21-OD",
    "CT-CL30-26-CL", "CT-RYL-OD", "CT-M-SLO-DS", "CT-FENDTW2-CL", "CT-GASMOL-DS", "CT-BLUEDV-OD",
    "CT-TGREM-OD", "CT-BOG2CP-DS", "CT-JAKE20-OD", "CT-UBER5B-DS", "CT-BAD6L-CL", "CT-CHGPRE-DS",
    "CT-FENDBLUE-CL", "CT-800-OD", "CT-STV5-5-BS", "CT-STV5-1-BS", "CT-BILLY-5-BS",
    "CT-BILLY-1-BS", "CT-RB8-BS", "CT-800-OD2", "CT-8100-DS", "CT-BAD6L-DS", "CT-BOG2CP-CL",
    "CT-BOGF30-CL", "CT-BRIT-M4-DS", "CT-BZERO-OD", "CT-CHUGGA-DS", "CT-CPLEX-OD", "CT-ED50-DS",
    "CT-EGNAT-CL", "CT-FJOSE-DS", "CT-IRAIL-DS", "CT-JIMI-2-OD", "CT-MULTI-DS", "CT-PT50-DS",
    "CT-TRILY-DS", "CT-XM100-DS", "M-D102-BR-CR", "M-D102-BR-OD", "M-E570-CL", "M-E570-DS",
    "M-E530-MO-DS", "M-EV51-808-DS", "M-EV51-kuro-DS", "M-EV51-SD1-DS", "M-HOROD-BR-CL-FG",
    "M-HOROD-CR-FG", "M-HOROD-MD-OD-FG", "M-HOROD-OD-FG", "M-MS-GV2-DS", "M-MS-BLUESB-DS",
    "M-MS-J9-OD", "M-MS-J9-808-DS", "M-MS-410-CL1-FG", "M-MS-410-CL2-FG", "M-MS-410-OD1-FG",
    "M-MS-410-OD2-FG", "M-ME-DR-3CH", "M-ME-DR-3CH_808", "M-ME-DR-3CH_TS9",
    "M-SLO100-NRM-CRN-FG", "M-SLO100-OD", "M-OR-AD30-CH2-1", "M-OR-AD30-CH1-2", "M-EV-51-III-FG",
    "M-AC30-TB-FG", "M-AC30-TB-HI-FG", "M-AC30-TB-HOT-FG", "M-AC30-TB-HOT-FULL-FG",
    "M-ME-DR-Chu-FG", "M-ME-DR-MW-1-CH2-DT", "M-ME-DR-MW-2-CH3-TR", "M-MT100-LEAD", "M-PV605-LD-FG",
    "M-RIV-SD1", "M-RIV-OS2", "M-PV605-LD2-FG", "M-PVU-CH3", "M-LANY-IRT60", "M-LANY-IRT60-LD",
    "M-HT5-CL", "M-HT5-OD", "M-HT5-OD-FG", "M-HT5-CL-FG",
)  # fmt: skip

CAB = (
    "RonaldJC120_CG_87_0in_CapEdge", "Match412GAP_CG_7B_0in_CapEdge",
    "BognaB212VTY_CG_58_0in_CapEdge", "Hess212VTY_CG_I5_57_Mix1", "Mgan112C90_CG_414s_2in_CapEdge",
    "HK412PJ_NV_121_2in_Cap", "Fend312FBL_160_409_Mix1", "FriedV212V30_421_7B_Mix1",
    "Eddi3412V30_CG_609_421_Mix2wav", "BogOS412V30_1073_57_CapEdgeOAEQ",
    "VTH412V30E_NV_57_121_Mix1_1",
    "PivyCS212T75_CG_7B_0in_Cap", "Gas412V30_CG_57_0in_CapEdge", "Brit1960BB_58_121_Mix1",
    "FDTWRFBL_NV_84_0in_Cap", "Marco102_NV_121_2in_Cap", "MarcoNY212_NV_409_0in_Cap",
    "BogieWay210_NV_609_0in_Cap", "AmpegSVT410_CG_57_0in_Cap", "Angel212V30E_CG_7_121_Mix1",
    "Angel412V30_CGER_160_0_Cap", "BadBLK112SWT_CG_160_0in_Cap", "Barber212V30E_57_7B_Mix1",
    "Bogie412MV_160_121_Mix1", "BognaGF212T75_CG_103_0in_Cap", "BognaGF212T75_CG_609_0in_CapEdge",
    "BogOS412V30_1073_121_0_CapEQ", "Brit1960BB_7B_121_Mix1", "Brit425TEX_CG_609_0in_Cap",
    "Brit425TEX_CG_609_2in_CapEdge", "Bstar412MAN_CG_160_0in_Cap", "CarVai212ATY_CG_7B_0in_CapEdge",
    "DzB212G12ME_CG_160_2in_CapEdge", "Edd212V30E_160_57_Mix1", "EddIC412G65_CG_906_0in_CapEdge",
    "Fend59BGB_NV_414s_2in_Cap", "Gampe_SVT810_NV_160_0in_Cap", "Haide412V30_CG_160_121_Mix1",
    "Hess212AEDemon_CGER_160_0_Cap", "Hess412CB65_CG_58_0in_CapEdge", "HK412G12ME_7B_421_Mix1",
    "Match412AlnGld_CG_906_0in_CapEdge", "Mgan112AlBlu_7B_121_Mix1", "Ornage412G12M_NV_160_0in_Cap",
    "PivyCS212M20_CG_121_2in_Cap", "SuperDK12_NV_414s_0in_Cap", "VocsAC15AlSlv_CG_7_160_Mix1",
    "WME212AlnGld_CG_57160_0in_CapEdge", "WME212CB75_CG_906_0in_CapEdge", "ME_RO_KING_412_MIX",
    "Mars_1960B_412_MIX", "ENGL_XXL_4x12_57", "Fried_2x12_R121", "Fend_TWR_212_MIX",
    "Peavey_4x12_EDGE_57_5", "V0_AC_30_212_C414", "Hiwatt_4x12_1", "Hiwatt_4x12_2",
    "Me_TraditionalS_412_409", "Mar410H_1960_U87", "Orang_PPC412_e906", "Orang2_PPC412_M160",
    "Suhr_212_MIX", "DiezelFL_412_D440", "TraceElliot_4x12_57", "Bogner_Ubercab412_MIX",
    "EVH_Straight_412_C414", "Peavey1_4x12_EDGE_57_30", "Peavey2_4x12_EDGE_57_2", "Fried_2x12_e906",
    "Mars_1960B_412_M160", "Mars_1935B_MIX", "V0_AC_30_212_57", "Fend_TWR_212_MIX2",
    "Fend_BsmanTw_4x10_MIX", "Boogie_Standard_4x12_D440", "Bogner_212_D440", "Hartke410_SM7B",
    "EVH_412_Angled_MIX", "LANEY_Bs100_4x12_R121", "Peavey_Classic30_E906b", "Mars_1960A+B_MIX",
    "Diezel_212_57", "Wangs112_U87", "V0_TB18C1_57", "H&K_4x12_e609", "H&K_4x12_MIX",
    "HiwattSE412_MIX", "Ampeg4x12_FLAT58", "DarkglassDG212N_C414",
)  # fmt: skip

MODELS: dict[str, tuple[str, ...]] = {"DS": DS, "AMP": AMP, "CAB": CAB}
