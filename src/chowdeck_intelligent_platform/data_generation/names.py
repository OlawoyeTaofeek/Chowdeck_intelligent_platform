"""People's names per market, grouped by ethnic / language group.

A person's first name and surname come from the SAME group (a Yoruba first name with a
Yoruba surname), with a small share of mixed pairs, as with intermarriage or names taken at
marriage. Groups are weighted per country and, where it matters, per city (Lagos leans
Yoruba, Abuja Hausa and mixed, Kumasi Akan, Cape Town Afrikaans and English).

Common given names and surnames only; every combination is synthetic (no real people).
Pools are large enough for 500,000+ customers without every full name repeating constantly.
"""

from __future__ import annotations

import random
from dataclasses import dataclass


def _n(text: str) -> tuple[str, ...]:
    """Comma-separated names, so names with spaces ('van der Merwe') stay whole."""
    return tuple(name.strip() for name in text.split(",") if name.strip())


@dataclass(frozen=True, slots=True)
class NameGroup:
    male: tuple[str, ...]
    female: tuple[str, ...]
    last: tuple[str, ...]
    # Where a surname is itself gendered (Rwanda, Baganda), these replace `last` per gender.
    male_last: tuple[str, ...] = ()
    female_last: tuple[str, ...] = ()

    def surnames(self, female: bool) -> tuple[str, ...]:
        gendered = self.female_last if female else self.male_last
        return gendered + self.last if gendered else self.last


# Shared given names: Christian / English and Muslim names used across groups.
_NG_CHRISTIAN_M = _n("""Daniel, David, Samuel, Michael, Joshua, Victor, Emmanuel, Peter, John, Paul,
    Stephen, Joseph, Matthew, Timothy, Benjamin, Gabriel, Isaac, Moses, Solomon, Anthony,
    Charles, Henry, Kingsley, Godwin, Felix, Collins, Prince, Elijah, Caleb, Godspower""")
_NG_CHRISTIAN_F = _n("""Grace, Mary, Esther, Ruth, Deborah, Blessing, Precious, Favour, Joy, Mercy,
    Faith, Gloria, Patience, Comfort, Rebecca, Sarah, Elizabeth, Victoria, Jennifer, Stephanie,
    Christiana, Juliet, Vivian, Peace, Hope, Gift, Rita, Glory, Princess, Janet""")
_NG_MUSLIM_M = _n("""Ibrahim, Musa, Yusuf, Abdullahi, Abubakar, Aliyu, Umar, Usman, Muhammad, Ahmed,
    Suleiman, Ismail, Idris, Mustapha, Hamza, Abdulrahman, Jibril""")
_NG_MUSLIM_F = _n("""Aisha, Fatima, Zainab, Halima, Khadija, Maryam, Amina, Hafsat, Rahmat, Jamila""")

_EAST_CHRISTIAN_M = _n("""Brian, Kevin, Dennis, Collins, Peter, John, James, Victor, Joseph, David,
    Daniel, Samuel, Stephen, Paul, George, Francis, Kennedy, Eric, Ian, Moses, Joshua, Felix,
    Edwin, Allan, Patrick, Nicholas, Martin, Geoffrey, Wilson, Robert""")
_EAST_CHRISTIAN_F = _n("""Faith, Mercy, Grace, Esther, Mary, Purity, Joy, Cynthia, Ann, Caroline,
    Diana, Sharon, Lucy, Jane, Beatrice, Nancy, Winnie, Ruth, Eunice, Gladys, Irene, Sylvia,
    Janet, Lilian, Margaret, Christine, Maureen, Brenda, Doreen, Tabitha""")

_GH_CHRISTIAN_M = _n("""Michael, Emmanuel, Daniel, Samuel, Richard, Isaac, Prince, Eric, Frank,
    Kenneth, Stephen, Joseph, Ernest, Benjamin, George, Bernard, Francis, Solomon, Gideon,
    Godfred, Kingsley, Nathaniel, Ebenezer, Felix, Derrick""")
_GH_CHRISTIAN_F = _n("""Gifty, Mercy, Priscilla, Comfort, Dorcas, Linda, Vida, Gloria, Esther,
    Grace, Rita, Rose, Sandra, Patience, Joyce, Freda, Beatrice, Abigail, Doris, Evelyn,
    Matilda, Felicia, Rebecca, Barbara, Lydia""")

_ZA_ENGLISH_M = _n("""Michael, David, Daniel, Jason, Ryan, Matthew, Luke, Dylan, Sean, Ethan,
    Liam, Craig, Bradley, Kyle, Justin""")
_ZA_ENGLISH_F = _n("""Chloe, Emma, Jessica, Sarah, Megan, Nicole, Kelly, Lauren, Amy, Caitlin,
    Jade, Kirsty, Michelle, Nicola, Tracy""")


NAME_GROUPS: dict[str, dict[str, NameGroup]] = {
    "NG": {
        "yoruba": NameGroup(
            male=_n("""Tunde, Babatunde, Segun, Oluwaseun, Femi, Olufemi, Damilola, Ayodele,
                Kunle, Akinkunle, Tobi, Oluwatobi, Gbenga, Adewale, Wale, Bayo, Tayo, Dayo,
                Kayode, Kehinde, Taiwo, Yemi, Ayomide, Tolu, Tolulope, Seyi, Lanre, Bolaji,
                Ademola, Dapo, Niyi, Wole, Biodun, Sola, Rasheed, Azeez, Kazeem, Ridwan,
                Jamiu, Lukman""") + _NG_CHRISTIAN_M,
            female=_n("""Funmilayo, Temitope, Bukola, Yetunde, Folake, Kemi, Titilayo, Tolani,
                Adunni, Bisi, Bimpe, Funke, Ronke, Tope, Omolara, Abimbola, Adenike,
                Ebunoluwa, Feyisayo, Ifeoluwa, Morenike, Oluwakemi, Oyinkansola, Simisola,
                Toyin, Yewande, Iyabo, Modupe, Mojisola, Opeyemi, Teniola, Rukayat, Aminat,
                Kafayat, Mariam""") + _NG_CHRISTIAN_F,
            last=_n("""Adeyemi, Ogunleye, Adebayo, Olawale, Afolabi, Balogun, Oyelaran,
                Akinola, Ogundipe, Ojo, Salami, Adewale, Adeleke, Adeniyi, Ajayi, Akande,
                Alabi, Babalola, Bamidele, Fashola, Ogunbiyi, Ogunjobi, Oladipo, Olaniyan,
                Olatunji, Oyebanji, Oyewole, Adekunle, Akintola, Ilori, Odukoya, Ogunsanya,
                Olowu, Omotosho, Oni, Popoola, Sanni, Shittu, Lawal, Bakare, Raji, Oladele,
                Adesanya, Adegoke, Oyedele, Afolayan, Akinyemi, Olabode, Fagbemi,
                Durojaiye, Coker, Adeoye, Ogunde, Ayeni, Olayinka"""),
        ),
        "igbo": NameGroup(
            male=_n("""Chinedu, Emeka, Kelechi, Uche, Ifeanyi, Obinna, Chukwuma, Chidi,
                Chibuike, Chijioke, Chukwuemeka, Ikenna, Nnamdi, Obiora, Okechukwu, Somto,
                Tochukwu, Uchenna, Ebuka, Kenechukwu, Nonso, Onyekachi, Chinonso, Arinze,
                Ugochukwu, Ejike, Ekene, Izuchukwu, Chimezie, Azubuike""") + _NG_CHRISTIAN_M,
            female=_n("""Chioma, Ngozi, Adaeze, Amaka, Ifeoma, Nneka, Oluchi, Ebere, Chiamaka,
                Chinyere, Nkechi, Uju, Ogechi, Obiageli, Adaobi, Chidinma, Chinwe, Ijeoma,
                Nkiruka, Onyinye, Uzoamaka, Ugochi, Chinenye, Ebube, Somadina, Amarachi,
                Chizoba, Nwamaka, Ozioma, Adanna""") + _NG_CHRISTIAN_F,
            last=_n("""Okafor, Okonkwo, Eze, Nwosu, Chukwu, Okoro, Obi, Igwe, Onyeka, Okeke,
                Nwankwo, Okoye, Nwachukwu, Anyanwu, Obiora, Nwafor, Udeh, Uzor, Ibe, Agu,
                Ani, Nwaeze, Onuoha, Ugwu, Ezeani, Mbah, Ogbu, Nnaji, Okolie, Obasi, Nwoke,
                Ekwueme, Iwu, Nwokolo, Onwuka, Uchendu, Okpara, Emenike, Ezeh, Odo, Orji,
                Nwigwe, Ekwe, Nwadike, Opara"""),
        ),
        "hausa_fulani": NameGroup(
            male=_n("""Sani, Kabiru, Bashir, Garba, Haruna, Shehu, Nasiru, Auwal, Yakubu,
                Tijani, Aminu, Nuhu, Murtala, Salisu, Faruk, Lawal, Danjuma, Zakari,
                Abdulkadir, Mahmud""") + _NG_MUSLIM_M,
            female=_n("""Hauwa, Hadiza, Sadiya, Bilkisu, Hajara, Rahama, Zulaiha, Ummi,
                Nafisa, Firdausi, Salamatu, Binta, Rabi, Saratu, Habiba, Asma'u, Maimuna,
                Jummai, Ladi, Rakiya""") + _NG_MUSLIM_F,
            last=_n("""Bello, Abdullahi, Ibrahim, Danjuma, Umar, Usman, Aliyu, Musa, Yusuf,
                Garba, Mohammed, Abubakar, Sani, Suleiman, Haruna, Shehu, Bala, Yakubu,
                Adamu, Isa, Ahmed, Dauda, Idris, Tanko, Abdulkadir, Kabir, Mahmud, Nuhu,
                Gambo, Dikko, Sambo, Jibrin, Bashir, Tukur, Inuwa, Hassan, Lamido, Waziri,
                Magaji, Dahiru"""),
        ),
        "south_south": NameGroup(
            male=_n("""Osagie, Osaro, Efosa, Ehis, Eghosa, Osas, Etim, Effiong, Inyang,
                Ubong, Ime, Ebi, Tamuno, Ovie, Ejiro, Tega, Onome, Oghenekaro""")
                + _NG_CHRISTIAN_M,
            female=_n("""Efe, Eki, Osayuki, Ivie, Ekaette, Imaobong, Mfon, Ebiere, Preye,
                Tamara, Oghenetega, Ese, Edirin, Ufuoma, Uduak, Itoro, Idara, Ekemini""")
                + _NG_CHRISTIAN_F,
            last=_n("""Osagie, Igbinedion, Omoregie, Obaseki, Ehigiator, Ighodaro, Edosomwan,
                Okojie, Iyamu, Uwaifo, Etim, Effiong, Bassey, Udoh, Akpan, Ekpo, Okon,
                Inyang, Essien, Umoh, Ita, Briggs, Dokubo, Amachree, Jumbo, George, Harry,
                Edewor, Ogbe, Omatseye"""),
        ),
    },
    "GH": {
        "akan": NameGroup(
            male=_n("""Kwame, Kofi, Kwabena, Yaw, Kwaku, Kojo, Kwasi, Kwesi, Kwadwo, Ekow,
                Kobina, Fiifi, Ebo, Nana, Kwamena""") + _GH_CHRISTIAN_M,
            female=_n("""Ama, Akosua, Abena, Adwoa, Afua, Yaa, Efua, Esi, Akua, Adjoa, Aba,
                Ekua, Araba, Afia, Maame, Serwaa, Konadu, Nhyira""") + _GH_CHRISTIAN_F,
            last=_n("""Mensah, Owusu, Boateng, Asante, Osei, Agyemang, Appiah, Darko, Ofori,
                Amoah, Acheampong, Ansah, Frimpong, Adjei, Amponsah, Asamoah, Baffour,
                Bonsu, Danquah, Kusi, Kyei, Manu, Opoku, Oppong, Sarpong, Twumasi, Yeboah,
                Antwi, Gyamfi, Ampofo, Asare, Boakye, Donkor, Kwarteng, Nyarko, Obeng,
                Ofosu, Poku, Takyi, Wiredu, Agyei, Amankwah, Annan, Essien, Badu"""),
        ),
        "ga_adangbe": NameGroup(
            male=_n("Nii, Ayi, Tetteh, Nortey, Ashie") + _GH_CHRISTIAN_M,
            female=_n("Naa, Dedei, Korkor, Momo, Adoley, Kai") + _GH_CHRISTIAN_F,
            last=_n("""Quaye, Tetteh, Addo, Lamptey, Quartey, Nortey, Ankrah, Aryee, Kotey,
                Odoi, Okine, Sowah, Tagoe, Ashitey, Laryea, Lartey, Allotey, Armah,
                Adjetey, Clottey, Narh, Teye, Ashong, Odartey"""),
        ),
        "ewe": NameGroup(
            male=_n("Kodzo, Elikem, Selorm, Senyo, Edem, Mawuli, Etornam, Selasi, Komla, Yao")
                + _GH_CHRISTIAN_M,
            female=_n("Delali, Esinam, Dzifa, Enyonam, Akpene, Mawusi, Abla, Afi, Sena, Elinam")
                + _GH_CHRISTIAN_F,
            last=_n("""Agbeko, Agbenyega, Amegah, Ahiable, Gbeho, Kpodo, Fiawoo, Agbodza,
                Dogbe, Gbedemah, Ahadzi, Atsu, Kumah, Tamakloe, Klutse, Avevor, Mensah,
                Agbemenu, Dzidzienyo, Kuma"""),
        ),
        "northern": NameGroup(
            male=_n("""Abdul, Alhassan, Fuseini, Mohammed, Ibrahim, Issah, Yakubu, Abdulai,
                Iddrisu, Salifu, Mahama, Osman, Rashid, Sulemana, Mumuni, Seidu"""),
            female=_n("""Ayishetu, Fati, Hawa, Mariam, Memunatu, Rahinatu, Salamatu, Zenabu,
                Amina, Adiza, Asana, Sala"""),
            last=_n("""Alhassan, Mahama, Abdulai, Iddrisu, Fuseini, Issah, Salifu, Yakubu,
                Seidu, Mumuni, Abubakari, Sulemana, Mohammed, Zakaria, Inusah, Haruna,
                Tahiru, Dramani"""),
        ),
    },
    "KE": {
        "kikuyu": NameGroup(
            male=_n("Kamau, Mwangi, Njoroge, Kimani, Kariuki, Wainaina, Gitau") + _EAST_CHRISTIAN_M,
            female=_n("""Wanjiku, Njeri, Wambui, Nyambura, Wairimu, Wanjiru, Wangari,
                Muthoni, Waithera, Njoki""") + _EAST_CHRISTIAN_F,
            last=_n("""Kamau, Mwangi, Njoroge, Kariuki, Kimani, Maina, Githinji, Wainaina,
                Macharia, Kinyua, Gitau, Njuguna, Mugo, Ndungu, Waweru, Karanja, Kiarie,
                Muriuki, Mburu, Kuria, Nganga, Irungu, Wachira, Ngugi, Kahiga"""),
        ),
        "luo": NameGroup(
            male=_n("Otieno, Odhiambo, Ochieng, Omondi, Onyango, Owino, Okoth, Ouma, Opiyo")
                + _EAST_CHRISTIAN_M,
            female=_n("Akinyi, Achieng, Atieno, Adhiambo, Anyango, Awino, Akoth, Auma, Apiyo")
                + _EAST_CHRISTIAN_F,
            last=_n("""Otieno, Odhiambo, Ochieng, Omondi, Onyango, Owino, Okoth, Ouma, Oduor,
                Opiyo, Oloo, Ogola, Oketch, Okello, Ojwang, Odero, Obiero, Okumu"""),
        ),
        "luhya": NameGroup(
            male=_n("Wafula, Wanyama, Barasa, Simiyu, Wekesa, Makokha") + _EAST_CHRISTIAN_M,
            female=_n("Nafula, Nekesa, Nasimiyu, Naliaka, Nanjala, Namalwa") + _EAST_CHRISTIAN_F,
            last=_n("""Wanjala, Wafula, Wanyama, Barasa, Simiyu, Wekesa, Makokha, Wamalwa,
                Khaemba, Shikuku, Masinde, Mukhwana, Wangila, Nyongesa, Wesonga"""),
        ),
        "kalenjin": NameGroup(
            male=_n("""Kiprono, Kibet, Kiptoo, Kipchumba, Kiprotich, Kipkemboi, Kiplagat,
                Kiprop, Kimutai, Kipruto""") + _EAST_CHRISTIAN_M,
            female=_n("""Chebet, Jepchirchir, Jepkosgei, Chepkoech, Jeptoo, Cherono,
                Chepngetich, Jelagat, Chelangat, Jerono""") + _EAST_CHRISTIAN_F,
            last=_n("""Kiptoo, Cheruiyot, Kiprono, Kibet, Koech, Rotich, Langat, Kirui,
                Kosgei, Too, Kiprop, Tanui, Bett, Mutai, Ngeno, Korir, Chirchir, Kemboi, Sang"""),
        ),
        "kamba": NameGroup(
            male=_n("Mutua, Musyoka, Mutuku, Kioko, Muthoka") + _EAST_CHRISTIAN_M,
            female=_n("Mwikali, Mueni, Ndinda, Mwende, Kanini, Ndunge, Syokau") + _EAST_CHRISTIAN_F,
            last=_n("""Mutua, Musyoka, Mutuku, Kioko, Muthoka, Kilonzo, Nzioka, Kyalo, Mbithi,
                Mulwa, Muli, Ndambuki, Wambua, Mumo"""),
        ),
        "coastal_swahili": NameGroup(
            male=_n("Hassan, Ali, Omar, Juma, Bakari, Salim, Rashid, Abdallah, Mohamed, Athman, Said"),
            female=_n("Fatuma, Mwanaisha, Zuhura, Halima, Amina, Mwajuma, Rehema, Saida, Khadija"),
            last=_n("""Hassan, Ali, Omar, Juma, Bakari, Salim, Abdallah, Mohamed, Said, Athman,
                Mwinyi, Kassim, Rashid, Mwakio"""),
        ),
    },
    "ZA": {
        "nguni": NameGroup(
            male=_n("""Sipho, Bongani, Mandla, Themba, Sibusiso, Siyabonga, Thulani,
                Nkosinathi, Lwazi, Sanele, Mthokozisi, Andile, Njabulo, Lungelo, Sifiso,
                Bheki, Mlungisi, Luthando, Siyabulela, Lunga, Ayabonga, Lonwabo, Xolani,
                Vuyo, Thando, Sizwe, Mandisi""") + _ZA_ENGLISH_M,
            female=_n("""Nomvula, Thandeka, Zanele, Ayanda, Busisiwe, Nandi, Nomsa, Thandiwe,
                Sibongile, Nonhlanhla, Zodwa, Nokuthula, Lindiwe, Hlengiwe, Mbali, Nosipho,
                Zinhle, Philile, Siphokazi, Zukiswa, Nomvuyo, Akhona, Asanda, Bulelwa,
                Thembeka, Noluthando, Yonela, Zintle, Sinazo, Unathi""") + _ZA_ENGLISH_F,
            last=_n("""Nkosi, Dlamini, Ndlovu, Khumalo, Zulu, Mthembu, Sithole, Ngcobo, Mkhize,
                Buthelezi, Zungu, Shabalala, Cele, Ntuli, Gumede, Mahlangu, Mabaso,
                Mazibuko, Hadebe, Ngubane, Zwane, Mthethwa, Ndaba, Khanyile, Nxumalo,
                Mbatha, Majola, Shezi, Mabuza, Masilela, Nkambule, Simelane, Dube, Shongwe,
                Nyathi, Tshabalala, Mkhwanazi, Mabena"""),
        ),
        "sotho_tswana": NameGroup(
            male=_n("""Thabo, Tshepo, Kagiso, Neo, Lebogang, Tumelo, Katlego, Kabelo, Teboho,
                Mpho, Thato, Tebogo, Lesego, Bokang, Pule, Tshiamo, Itumeleng, Motlatsi""")
                + _ZA_ENGLISH_M,
            female=_n("""Lerato, Palesa, Naledi, Refilwe, Karabo, Mpho, Dineo, Boitumelo,
                Keabetswe, Kgomotso, Masego, Nthabiseng, Lebohang, Puleng, Rethabile,
                Kamogelo, Tebogo, Lesedi""") + _ZA_ENGLISH_F,
            last=_n("""Mokoena, Mofokeng, Molefe, Mohapi, Motaung, Tau, Phiri, Moloi, Masilo,
                Mosia, Mokwena, Mashaba, Maluleke, Baloyi, Chauke, Mathebula, Mudau,
                Kekana, Ledwaba, Modise, Matlala, Kgosana, Mashigo, Maponya, Nkadimeng,
                Sekgobela, Lekganyane, Tlou"""),
        ),
        "afrikaans": NameGroup(
            male=_n("""Johan, Pieter, Ruan, Jan, Hendrik, Gerhard, Francois, Willem, Andries,
                Christo, Jaco, Riaan, Stefan, Wikus, Danie, Marius, Jacques, Louis"""),
            female=_n("""Anika, Lize, Marike, Elmarie, Annelie, Liezel, Carien, Mariska, Elsabe,
                Charlize, Marelize, Riana, Anri, Chantelle, Ilse, Monique"""),
            last=_n("""van der Merwe, Botha, Coetzee, Pretorius, Nel, du Plessis, Venter,
                van Wyk, Steyn, Fourie, Joubert, Kruger, du Toit, Swanepoel, Smit, le Roux,
                van Zyl, Visser, Marais, Engelbrecht, Jacobs, Erasmus, Meyer, Potgieter,
                Olivier, Vermeulen"""),
        ),
        "english": NameGroup(
            male=_ZA_ENGLISH_M,
            female=_ZA_ENGLISH_F,
            last=_n("""Smith, Brown, Williams, Taylor, Johnson, Jones, Wilson, Thompson, Evans,
                Walker, Robinson, Clarke, Martin, Murray, Edwards, Harris, Adams, Wood,
                Hughes, Green"""),
        ),
        "indian": NameGroup(
            male=_n("Rajesh, Sanjay, Vishal, Nikhil, Rohan, Ashwin, Kishore, Suren, Prakash, Dinesh"),
            female=_n("Priya, Kavitha, Anisha, Nisha, Shanthi, Kerisha, Kamini, Sharmila, Leela, Yashica"),
            last=_n("""Naidoo, Pillay, Govender, Reddy, Moodley, Chetty, Singh, Maharaj,
                Padayachee, Moonsamy, Perumal, Nair, Ramsamy"""),
        ),
    },
    "RW": {
        "kinyarwanda": NameGroup(
            male=_n("""Jean, Eric, Patrick, Emmanuel, Olivier, Didier, Claude, Innocent,
                Fabrice, Kevin, Yves, Aimable, Gilbert, Theogene, Jean Paul, Jean Claude,
                Jean Bosco, Alphonse, Celestin, Damascene, Evariste, Faustin, Gaspard,
                Hubert, Janvier, Joseph, Pacifique, Prosper, Samuel, Thierry, Valens,
                Bertrand, Cedric, Christian, Daniel, David, Fiston, Herve, Arnaud"""),
            female=_n("""Aline, Diane, Grace, Josiane, Clarisse, Solange, Divine, Ange, Chantal,
                Esperance, Liliane, Sandrine, Vestine, Yvette, Alice, Claudine, Clementine,
                Denise, Francine, Gisele, Immaculee, Jeanne, Josephine, Marie Claire, Odette,
                Pascaline, Sylvie, Vanessa, Aimee, Belise, Carine, Delphine, Germaine"""),
            # Kinyarwanda surnames are personal names; many are clearly male or female.
            last=_n("Mugisha, Uwimana, Iradukunda, Ishimwe, Tuyishime, Rukundo, Kwizera"),
            male_last=_n("""Niyonzima, Habimana, Nshimiyimana, Ndayisaba, Hakizimana,
                Nsengiyumva, Bizimana, Niyonsenga, Manzi, Ntwari, Gatete, Shema,
                Byiringiro, Nkurunziza, Munyaneza, Ndikumana, Nizeyimana, Twagirimana"""),
            female_last=_n("""Mukamana, Uwase, Ingabire, Murekatete, Umutoni, Uwamahoro,
                Mukandayisenga, Mutoni, Umuhoza, Uwera, Uwineza, Nyiraneza, Mukeshimana,
                Kamikazi"""),
        ),
    },
    "UG": {
        "baganda": NameGroup(
            male=_EAST_CHRISTIAN_M + _n("Fred, Godfrey, Richard, Simon, Arthur, Julius, Lawrence, Ivan, Ronald, Henry"),
            female=_EAST_CHRISTIAN_F + _n("Prossy, Annet, Harriet, Juliet, Phiona, Stella, Agnes, Florence, Patience, Rebecca"),
            last=_n("Kizza"),
            male_last=_n("""Mukasa, Kato, Ssebunya, Musoke, Ssemakula, Lubega, Kiggundu,
                Ssekandi, Mugerwa, Kasozi, Kawooya, Lwanga, Ssali, Mutebi, Wasswa, Kigozi,
                Kalule, Ssempala, Kateregga"""),
            female_last=_n("""Nakato, Namutebi, Nabukenya, Nalubega, Nakimuli, Namuli,
                Nansubuga, Nakitende, Nalwanga, Babirye, Namubiru, Nankya, Nassali,
                Nakayiza, Nanteza, Namagembe"""),
        ),
        "acholi_langi": NameGroup(
            male=_EAST_CHRISTIAN_M,
            female=_EAST_CHRISTIAN_F,
            last=(),
            male_last=_n("Okello, Ocen, Opio, Odongo, Ojok, Okot, Otim, Oryem, Olanya, Opiyo"),
            female_last=_n("Akello, Atim, Achen, Aciro, Apio, Akot, Adong, Auma, Aber, Akumu"),
        ),
        "banyankole_bakiga": NameGroup(
            male=_EAST_CHRISTIAN_M + _n("Fred, Godfrey, Julius, Hillary, Edgar, Ambrose"),
            female=_EAST_CHRISTIAN_F + _n("Annet, Phiona, Prossy, Stella, Agnes, Peace"),
            last=_n("""Tumusiime, Byaruhanga, Ahimbisibwe, Mugisha, Atuhaire, Asiimwe,
                Twinomugisha, Tumwine, Byamugisha, Muhwezi, Mwesigwa, Tusiime, Arinaitwe,
                Kamugisha"""),
            female_last=_n("Kyomugisha, Kansiime, Natukunda, Ainembabazi, Kemigisha, Kyarikunda"),
        ),
    },
}

# Group mix per country, overridden per city where the population is clearly different.
GROUP_WEIGHTS: dict[str, dict[str, float]] = {
    "NG": {"yoruba": 0.40, "igbo": 0.30, "hausa_fulani": 0.18, "south_south": 0.12},
    "GH": {"akan": 0.55, "ga_adangbe": 0.18, "ewe": 0.15, "northern": 0.12},
    "KE": {"kikuyu": 0.28, "luo": 0.16, "luhya": 0.16, "kalenjin": 0.14, "kamba": 0.12,
           "coastal_swahili": 0.14},
    "ZA": {"nguni": 0.42, "sotho_tswana": 0.30, "afrikaans": 0.12, "english": 0.10, "indian": 0.06},
    "RW": {"kinyarwanda": 1.0},
    "UG": {"baganda": 0.55, "banyankole_bakiga": 0.25, "acholi_langi": 0.20},
}
CITY_GROUP_WEIGHTS: dict[str, dict[str, float]] = {
    "Lagos": {"yoruba": 0.50, "igbo": 0.30, "hausa_fulani": 0.08, "south_south": 0.12},
    "Ibadan": {"yoruba": 0.85, "igbo": 0.08, "hausa_fulani": 0.04, "south_south": 0.03},
    "Abuja": {"yoruba": 0.22, "igbo": 0.25, "hausa_fulani": 0.40, "south_south": 0.13},
    "Accra": {"akan": 0.45, "ga_adangbe": 0.30, "ewe": 0.17, "northern": 0.08},
    "Kumasi": {"akan": 0.82, "ga_adangbe": 0.04, "ewe": 0.04, "northern": 0.10},
    "Cape Town": {"nguni": 0.40, "sotho_tswana": 0.08, "afrikaans": 0.30, "english": 0.18,
                  "indian": 0.04},
}

# Share of people whose surname comes from another group of the same country.
P_MIXED_SURNAME = 0.08


def person_name(rng: random.Random, country: str, city: str | None, female: bool) -> tuple[str, str]:
    """(first_name, last_name) for someone living in this country / city."""
    groups = NAME_GROUPS[country]
    weights = CITY_GROUP_WEIGHTS.get(city or "", GROUP_WEIGHTS[country])
    group_name = rng.choices(list(weights), weights=list(weights.values()), k=1)[0]
    group = groups[group_name]
    first = rng.choice(group.female if female else group.male)

    surname_group = group
    if len(groups) > 1 and rng.random() < P_MIXED_SURNAME:
        surname_group = groups[rng.choice([g for g in groups if g != group_name])]
    return first, rng.choice(surname_group.surnames(female))


def _union(pick) -> dict[str, tuple[str, ...]]:
    """Every name of one kind per country, de-duplicated, in a stable order."""
    return {
        country: tuple(dict.fromkeys(name for group in groups.values() for name in pick(group)))
        for country, groups in NAME_GROUPS.items()
    }


# Flat pools per country, for places that need a name without a person (restaurant names).
MALE_FIRST_NAMES = _union(lambda g: g.male)
FEMALE_FIRST_NAMES = _union(lambda g: g.female)
LAST_NAMES = _union(lambda g: g.last + g.male_last + g.female_last)
