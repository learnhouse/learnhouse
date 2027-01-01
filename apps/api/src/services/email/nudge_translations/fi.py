"""Finnish nudge copy."""

STRINGS: dict[str, str] = {
    "nudge.common.unsubscribe": "Lopeta näiden sähköpostien tilaus",
    "nudge.common.footer": "Saat tämän viestin, koska olet organisaation {org_name} ylläpitäjä.",

    # Stat-strip labels. A label beside a bare number needs no plural
    # agreement, which is why the figures are not written into prose.
    "nudge.stat.courses": "Kurssit",
    "nudge.stat.chapters": "Luvut",
    "nudge.stat.lessons": "Oppitunnit",
    "nudge.stat.members": "Jäsenet",
    "nudge.stat.learners": "Oppijat",
    "nudge.stat.completed": "Suoritetut",

    # -- activation --------------------------------------------------------
    "nudge.activation.first_course_d1.subject": "Ensimmäinen kurssisi: {org_name}",
    "nudge.activation.first_course_d1.heading": "Valmiina, kun sinäkin olet",
    "nudge.activation.first_course_d1.body": "Organisaatio {org_name} on pystyssä ja odottaa ensimmäistä kurssiaan. Useimmat aloittavat pienesti: yksi aihe ja muutama oppitunti. Lisää voi tehdä aina myöhemmin.",
    "nudge.activation.first_course_d1.cta": "Luo ensimmäinen kurssisi",

    "nudge.activation.come_back_d2.subject": "Jatka siitä, mihin jäit",
    "nudge.activation.come_back_d2.heading": "Käyttöönotto odottaa yhä",
    "nudge.activation.come_back_d2.body": "Loit organisaation {org_name} etkä ole sen jälkeen käynyt siellä. Kaikki on edelleen tallessa, ja ensimmäisen kurssin saa alulle noin kymmenessä minuutissa.",
    "nudge.activation.come_back_d2.cta": "Siirry hallintapaneeliin",

    "nudge.activation.ai_course_help_d4.subject": "Tyhjä sivu on vaikein kohta",
    "nudge.activation.ai_course_help_d4.heading": "Anna tekoälyn kirjoittaa runko",
    "nudge.activation.ai_course_help_d4.body": "Jos {org_name} on vielä tyhjä, koska et tiedä, mistä aloittaa, kuvaile aiheesi, niin tekoäly luonnostelee luvut ja oppitunnit. Sinä muokkaat siitä eteenpäin.",
    "nudge.activation.ai_course_help_d4.cta": "Luonnostele kurssi tekoälyllä",

    "nudge.activation.import_existing_d5.subject": "Tuo se, mitä sinulla jo on",
    "nudge.activation.import_existing_d5.heading": "Sinun ei tarvitse aloittaa tyhjästä",
    "nudge.activation.import_existing_d5.body": "Jos aineistosi on jo dokumentteina, dioina tai vientitiedostona toiselta alustalta, voit tuoda sen organisaatioon {org_name} kirjoittamatta kaikkea uudelleen.",
    "nudge.activation.import_existing_d5.cta": "Tuo aineistosi",

    "nudge.activation.whats_blocking_d14.subject": "Mikä tuli tielle?",
    "nudge.activation.whats_blocking_d14.heading": "Saammeko kysyä, mikä pysäytti?",
    "nudge.activation.whats_blocking_d14.body": "Loit organisaation {org_name} pari viikkoa sitten etkä ole vielä lisännyt kurssia. Jos jokin oli epäselvää tai puuttui, haluaisimme tietää: vastaa tähän viestiin, niin se tulee suoraan meille.",

    "nudge.activation.last_call_d30.subject": "Viimeinen viesti: {org_name}",
    "nudge.activation.last_call_d30.heading": "Tämä on viimeinen",
    "nudge.activation.last_call_d30.body": "Organisaatiossa {org_name} on ollut hiljaista kuukauden ajan, joten lopetamme näiden viestien lähettämisen. Tilisi ja kaikki sen sisältö säilyvät. Jos palaat, kaikki on siellä, mihin sen jätit.",
    "nudge.activation.last_call_d30.cta": "Avaa hallintapaneeli",

    # -- content -----------------------------------------------------------
    "nudge.content.course_no_chapter_d1.subject": "Kurssi {course_name} kaipaa ensimmäistä lukuaan",
    "nudge.content.course_no_chapter_d1.heading": "Enää yksi luku puuttuu",
    "nudge.content.course_no_chapter_d1.body": "Kurssi {course_name} on olemassa, mutta siinä ei ole vielä lukuja, joten avattavaa ei ole. Luvut ovat vain osioita, ja yksi luku aihetta kohti toimii hyvin.",
    "nudge.content.course_no_chapter_d1.cta": "Lisää luku",

    "nudge.content.chapter_no_activity_d1.subject": "Lisää ensimmäinen oppitunti kurssille {course_name}",
    "nudge.content.chapter_no_activity_d1.heading": "Luvut ovat valmiina",
    "nudge.content.chapter_no_activity_d1.body": "Kurssilla {course_name} on lukuja, mutta ne ovat vielä tyhjiä. Oppitunti voi olla tekstisivu, video, visa tai mikä tahansa aiheeseen sopiva.",
    "nudge.content.chapter_no_activity_d1.cta": "Lisää oppitunti",

    "nudge.content.activity_unpublished_d2.subject": "Kurssin {course_name} oppitunnit eivät vielä näy",
    "nudge.content.activity_unpublished_d2.heading": "Oppitunnit ovat yhä piilossa",
    "nudge.content.activity_unpublished_d2.body": "Olet kirjoittanut oppitunteja kurssille {course_name}, mutta yhtäkään ei ole julkaistu, joten oppijat näkevät tyhjän kurssin. Julkaiseminen ei lukitse mitään, vaan voit muokata sisältöä sen jälkeenkin.",
    "nudge.content.activity_unpublished_d2.cta": "Julkaise oppitunnit",

    "nudge.content.course_draft_d3.subject": "Kurssi {course_name} on yhä luonnos",
    "nudge.content.course_draft_d3.heading": "Kurssi {course_name} on melkein valmis",
    "nudge.content.course_draft_d3.body": "Olet lisännyt oppitunteja kurssille {course_name}, mutta sitä ei ole vielä julkaistu, joten kukaan ei voi avata sitä. Kurssin ei tarvitse olla valmis. Julkaiseminen vain tuo sen näkyviin, ja voit muokata sitä sen jälkeenkin.",
    "nudge.content.course_draft_d3.cta": "Julkaise kurssi",

    "nudge.content.course_draft_d10.subject": "Kurssi {course_name} on ollut luonnoksena jo jonkin aikaa",
    "nudge.content.course_draft_d10.heading": "Se on luultavasti valmis",
    "nudge.content.course_draft_d10.body": "Kurssi {course_name} on odottanut julkaisua yli viikon. Kurssi tuntuu harvoin valmiilta. Julkaiseminen tuo sen näkyviin, ja voit parantaa sitä samalla, kun sitä jo luetaan.",
    "nudge.content.course_draft_d10.cta": "Julkaise kurssi",

    "nudge.content.thin_course_d5.subject": "Kurssi {course_name} kaipaisi vähän lisää",
    "nudge.content.thin_course_d5.heading": "Pari oppituntia koossa",
    "nudge.content.thin_course_d5.body": "Kurssilla {course_name} on toistaiseksi pari oppituntia. Kurssit toimivat yleensä paremmin, kun niitä on kourallinen, ja tekoäly voi luonnostella seuraavat olemassa olevan sisällön pohjalta.",
    "nudge.content.thin_course_d5.cta": "Lisää oppitunteja",

    "nudge.content.assignment_no_submissions_d5.subject": "Ei vielä palautuksia: {org_name}",
    "nudge.content.assignment_no_submissions_d5.heading": "Kukaan ei ole vielä palauttanut mitään",
    "nudge.content.assignment_no_submissions_d5.body": "Loit tehtävän organisaatiossa {org_name}, mutta palautuksia ei ole tullut. Kannattaa tarkistaa, että tehtävä on julkaistu ja että oppijasi pääsevät kurssille, johon se kuuluu.",
    "nudge.content.assignment_no_submissions_d5.cta": "Tarkista tehtävät",

    # -- audience ----------------------------------------------------------
    "nudge.audience.published_no_members_d1.subject": "Kurssi {course_name} on julkaistu, mutta siellä ei ole vielä ketään",
    "nudge.audience.published_no_members_d1.heading": "Nyt on aika kutsua joku",
    "nudge.audience.published_no_members_d1.body": "Kurssi {course_name} on julkaistu ja valmis luettavaksi. Organisaatiossa {org_name} ei ole vielä yhtään oppijaa, joten seuraava askel on kutsua ne, joille kirjoitit sen.",
    "nudge.audience.published_no_members_d1.cta": "Kutsu oppijoita",

    "nudge.audience.published_no_members_d7.subject": "Kurssilla {course_name} ei ole vieläkään oppijoita",
    "nudge.audience.published_no_members_d7.heading": "Viikko julkaisusta, ei yhtään lukijaa",
    "nudge.audience.published_no_members_d7.body": "Kurssi {course_name} on ollut julkaistuna viikon, eikä organisaatiossa {org_name} ole vieläkään oppijoita. Voit kutsua ihmisiä yksitellen, liittää listan tai jakaa liittymislinkin.",
    "nudge.audience.published_no_members_d7.cta": "Kutsu ihmisiä",

    "nudge.audience.members_no_enrollment_d3.subject": "Oppijasi eivät ole vielä aloittaneet",
    "nudge.audience.members_no_enrollment_d3.heading": "He liittyivät mutta eivät ole avanneet mitään",
    "nudge.audience.members_no_enrollment_d3.body": "Organisaatioon {org_name} on liittynyt ihmisiä, mutta kukaan ei ole aloittanut kurssia. Lyhyt viesti ja suora linkki yleensä riittävät, sillä useimmat eivät vain ole vielä löytäneet perille.",
    "nudge.audience.members_no_enrollment_d3.cta": "Näytä jäsenet",

    "nudge.audience.share_public_page_d14.subject": "Kurssisivusi on julkinen: tässä linkki",
    "nudge.audience.share_public_page_d14.heading": "Kuka tahansa linkin saanut voi lukea sen",
    "nudge.audience.share_public_page_d14.body": "Kurssi {course_name} on julkinen, joten voit jakaa sen missä vain, eivätkä lukijat tarvitse ensin kutsua. Lähetä alla oleva linkki.",
    "nudge.audience.share_public_page_d14.cta": "Näytä julkinen sivu",

    "nudge.audience.stalled_learners_d14.subject": "Osa oppijoista jäi kesken",
    "nudge.audience.stalled_learners_d14.heading": "Muutama on jumahtanut",
    "nudge.audience.stalled_learners_d14.body": "Osa organisaation {org_name} oppijoista aloitti kurssin eikä ole palannut pariin viikkoon. Usein kannattaa lähettää heille viesti tai katsoa, mihin he jäivät.",
    "nudge.audience.stalled_learners_d14.cta": "Tarkista oppijoiden tilanne",

    # -- monetization ------------------------------------------------------
    "nudge.monetization.course_limit_d1.subject": "Olet käyttänyt kaikki paketin {plan_name} kurssit",
    "nudge.monetization.course_limit_d1.heading": "Kurssiraja on täynnä",
    "nudge.monetization.course_limit_d1.body": "Organisaatiolla {org_name} on käytössä paketti {plan_name}, ja kaikki siihen sisältyvät kurssit on käytetty. Jos haluat jatkaa rakentamista, vaihtamalla pakettiin {next_plan} raja poistuu.",
    "nudge.monetization.course_limit_d1.cta": "Näytä paketit",

    "nudge.monetization.member_limit_near.subject": "Olet lähellä paketin {plan_name} jäsenrajaa",
    "nudge.monetization.member_limit_near.heading": "Jäsenraja on melkein täynnä",
    "nudge.monetization.member_limit_near.body": "Organisaation {org_name} jäsenmäärä lähestyy paketin {plan_name} sallimaa rajaa. Vaihto pakettiin {next_plan} nostaa rajaa, joten ketään ei käännytetä pois kesken tilin luomisen.",
    "nudge.monetization.member_limit_near.cta": "Näytä paketit",

    "nudge.monetization.ai_credits_low.subject": "Tekoälykrediittisi ovat melkein lopussa",
    "nudge.monetization.ai_credits_low.heading": "Tekoälykrediitit ovat vähissä",
    "nudge.monetization.ai_credits_low.body": "Organisaatio {org_name} on käyttänyt suurimman osan pakettiin {plan_name} sisältyvistä tekoälykrediiteistä. Paketissa {next_plan} niitä on enemmän, jos tekoälystä on tullut osa tapaasi rakentaa kursseja.",
    "nudge.monetization.ai_credits_low.cta": "Näytä paketit",

    "nudge.monetization.upgrade_recap_d21.subject": "Mitä paketti {next_plan} toisi lisää: {org_name}",
    "nudge.monetization.upgrade_recap_d21.heading": "Olet rakentanut jotain todellista",
    "nudge.monetization.upgrade_recap_d21.body": "Organisaatiolla {org_name} on julkaistuja kursseja ja niillä lukijoita. Paketti {next_plan} tuo tilaa kasvaa sekä muutaman asian, jotka eivät sisälly pakettiin {plan_name}. Siihen kannattaa tutustua, jos aiot laajentaa.",
    "nudge.monetization.upgrade_recap_d21.cta": "Vertaile paketteja",

    # -- dormancy ----------------------------------------------------------
    "nudge.dormancy.no_login_14d.subject": "Hiljaista on ollut: {org_name}",
    "nudge.dormancy.no_login_14d.heading": "Pari viikkoa on vierähtänyt",
    "nudge.dormancy.no_login_14d.body": "Organisaatiossa {org_name} mikään ei ole muuttunut viime käyntisi jälkeen. Jos jokin jäi kesken, se on yhä juuri siinä, mihin sen jätit.",
    "nudge.dormancy.no_login_14d.cta": "Avaa hallintapaneeli",

    "nudge.dormancy.no_login_30d.subject": "Kurssisi ovat yhä tallessa: {org_name}",
    "nudge.dormancy.no_login_30d.heading": "Muutama viikko on vierähtänyt",
    "nudge.dormancy.no_login_30d.body": "Mikään ei ole muuttunut poissa ollessasi: {org_name} ja kaikki sen sisältö ovat juuri siinä, mihin ne jätit. Jatkaminen onnistuu yhdellä klikkauksella.",
    "nudge.dormancy.no_login_30d.cta": "Avaa hallintapaneeli",

    "nudge.dormancy.no_login_60d.subject": "Viimeinen kuulumisten kysely: {org_name}",
    "nudge.dormancy.no_login_60d.heading": "Jätämme sinut rauhaan",
    "nudge.dormancy.no_login_60d.body": "Organisaatiossa {org_name} on ollut hiljaista pari kuukautta, joten tämä on toistaiseksi viimeinen näistä viesteistä. Kaikki rakentamasi säilyy täsmälleen ennallaan siihen asti, kun haluat palata.",
    "nudge.dormancy.no_login_60d.cta": "Avaa hallintapaneeli",

    "nudge.dormancy.winback_q.subject": "Mitä uutta viime käyntisi jälkeen: {org_name}",
    "nudge.dormancy.winback_q.heading": "Muutama asia on muuttunut",
    "nudge.dormancy.winback_q.body": "Edellisestä käynnistäsi organisaatiossa {org_name} on jo aikaa. Tuote on sen jälkeen kehittynyt melko paljon, ja kaikki rakentamasi on yhä tallessa.",
    "nudge.dormancy.winback_q.cta": "Käy katsomassa",

    # -- milestone ---------------------------------------------------------
    "nudge.milestone.first_course_published.subject": "Kurssi {course_name} on julkaistu",
    "nudge.milestone.first_course_published.heading": "Julkaisit ensimmäisen kurssisi",
    "nudge.milestone.first_course_published.body": "Kurssi {course_name} on julkaistu ja luettavissa. Seuraavaksi eniten merkitsee, että joku lukee sen, vaikka aluksi vain yksi tai kaksi ihmistä.",
    "nudge.milestone.first_course_published.cta": "Kutsu ensimmäiset oppijasi",

    "nudge.milestone.first_learner_enrolled.subject": "Joku aloitti kurssin {course_name}",
    "nudge.milestone.first_learner_enrolled.heading": "Ensimmäinen oppijasi on mukana",
    "nudge.milestone.first_learner_enrolled.body": "Organisaatiossa {org_name} on ensimmäistä kertaa aloitettu kurssi. Voit seurata oppijan etenemistä hallintapaneelista.",
    "nudge.milestone.first_learner_enrolled.cta": "Näytä edistyminen",

    "nudge.milestone.first_completion.subject": "Joku suoritti kurssin: {org_name}",
    "nudge.milestone.first_completion.heading": "Ensimmäinen suoritus",
    "nudge.milestone.first_completion.body": "Oppija on suorittanut kurssin alusta loppuun organisaatiossa {org_name}. Jos haluat huomioida sen kunnolla, voit lisätä todistuksen tai alkaa rakentaa seuraavaa.",
    "nudge.milestone.first_completion.cta": "Avaa hallintapaneeli",

    # -- reactivation ------------------------------------------------------
    "nudge.reactivation.opener.subject": "Akatemiasi on yhä tallessa: {org_name}",
    "nudge.reactivation.opener.heading": "Yhä tallessa, juuri kuten jätit sen",
    "nudge.reactivation.opener.body": "Organisaatioon {org_name} ei ole koskettu viime käyntisi jälkeen: jokainen kurssi, luku ja oppitunti on siinä, mihin sen jätit. Jos haluat jatkaa, siihen riittää yksi klikkaus.",
    "nudge.reactivation.opener.cta": "Avaa hallintapaneeli",
    "nudge.reactivation.whats_changed.subject": "LearnHousessa on muuttunut muutama asia",
    "nudge.reactivation.whats_changed.heading": "Viime käyntisi jälkeen",
    "nudge.reactivation.whats_changed.body": "Tuote on kehittynyt melko paljon sillä aikaa, kun organisaatiossa {org_name} on ollut hiljaista: editoria, kurssityökaluja ja oppijoiden tapaa käydä aineistoa läpi on uudistettu kunnolla. Kaikki rakentamasi toimii edelleen täsmälleen kuten ennenkin.",
    "nudge.reactivation.whats_changed.cta": "Katso uutuudet",
    "nudge.reactivation.need_a_hand.subject": "Tarvitsetko apua paluuseen: {org_name}?",
    "nudge.reactivation.need_a_hand.heading": "Onko jokin esteenä?",
    "nudge.reactivation.need_a_hand.body": "Jos organisaation {org_name} pysähtymiseen oli syy (jokin epäselvä, jokin puuttui tai aika ei vain riittänyt), haluaisimme todella kuulla sen. Vastaa tähän viestiin, niin se tulee suoraan meille.",
    "nudge.reactivation.closing.subject": "Viimeinen viesti: {org_name}",
    "nudge.reactivation.closing.heading": "Lopetamme tähän",
    "nudge.reactivation.closing.body": "Tämä on viimeinen näistä viesteistä. Organisaatio {org_name} säilyy täsmälleen ennallaan, eikä mikään vanhene. Jos joskus haluat palata, kaikki odottaa sinua.",
    "nudge.reactivation.closing.cta": "Avaa hallintapaneeli",
}
