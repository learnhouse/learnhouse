"""Catalan nudge copy."""

STRINGS: dict[str, str] = {
    "nudge.common.unsubscribe": "Cancel·la la subscripció a aquests correus",
    "nudge.common.footer": "Reps aquest correu perquè administres {org_name}.",

    # Stat-strip labels. A label beside a bare number needs no plural
    # agreement, which is why the figures are not written into prose.
    "nudge.stat.courses": "Cursos",
    "nudge.stat.chapters": "Capítols",
    "nudge.stat.lessons": "Lliçons",
    "nudge.stat.members": "Membres",
    "nudge.stat.learners": "Estudiants",
    "nudge.stat.completed": "Completats",

    # -- activation --------------------------------------------------------
    "nudge.activation.first_course_d1.subject": "El teu primer curs a {org_name}",
    "nudge.activation.first_course_d1.heading": "Quan vulguis",
    "nudge.activation.first_course_d1.body": "L'organització {org_name} està configurada i espera el primer curs. La majoria de gent comença amb poca cosa: un tema i unes quantes lliçons. Sempre hi pots afegir més endavant.",
    "nudge.activation.first_course_d1.cta": "Crea el teu primer curs",

    "nudge.activation.come_back_d2.subject": "Continua des d'on ho vas deixar",
    "nudge.activation.come_back_d2.heading": "La configuració encara t'espera",
    "nudge.activation.come_back_d2.body": "Vas configurar {org_name} i no hi has tornat des d'aleshores. Tot continua al seu lloc, i preparar un primer curs porta uns deu minuts.",
    "nudge.activation.come_back_d2.cta": "Ves al tauler",

    "nudge.activation.ai_course_help_d4.subject": "El més difícil és el full en blanc",
    "nudge.activation.ai_course_help_d4.heading": "Deixa que la IA escrigui l'esquema",
    "nudge.activation.ai_course_help_d4.body": "Si {org_name} encara no té contingut perquè no saps per on començar, descriu el tema i la IA farà un esborrany dels capítols i les lliçons. Després ho edites com vulguis.",
    "nudge.activation.ai_course_help_d4.cta": "Crea un esborrany de curs amb IA",

    "nudge.activation.import_existing_d5.subject": "Porta el que ja tens",
    "nudge.activation.import_existing_d5.heading": "No cal que comencis de zero",
    "nudge.activation.import_existing_d5.body": "Si ja tens el material en documents, diapositives o una exportació d'una altra plataforma, el pots portar a {org_name} en lloc de tornar-lo a escriure.",
    "nudge.activation.import_existing_d5.cta": "Importa el teu material",

    "nudge.activation.whats_blocking_d14.subject": "Què t'ha frenat?",
    "nudge.activation.whats_blocking_d14.heading": "Et podem preguntar què t'ha aturat?",
    "nudge.activation.whats_blocking_d14.body": "Vas configurar {org_name} fa un parell de setmanes i encara no hi has afegit cap curs. Si alguna cosa era confusa o hi faltava, ens agradaria saber-ho: respon aquest correu i ens arribarà directament.",

    "nudge.activation.last_call_d30.subject": "Últim correu sobre {org_name}",
    "nudge.activation.last_call_d30.heading": "Aquest és l'últim",
    "nudge.activation.last_call_d30.body": "Fa un mes que no hi ha activitat a {org_name}, així que deixarem d'enviar aquests correus. El teu compte i tot el que conté es mantenen; si tornes, ho trobaràs tot on ho vas deixar.",
    "nudge.activation.last_call_d30.cta": "Obre el tauler",

    # -- content -----------------------------------------------------------
    "nudge.content.course_no_chapter_d1.subject": "Al curs {course_name} li falta el primer capítol",
    "nudge.content.course_no_chapter_d1.heading": "Només et falta un capítol",
    "nudge.content.course_no_chapter_d1.body": "El curs {course_name} existeix, però encara no té capítols, així que no hi ha res per obrir. Els capítols són simples seccions; un per tema funciona bé.",
    "nudge.content.course_no_chapter_d1.cta": "Afegeix un capítol",

    "nudge.content.chapter_no_activity_d1.subject": "Afegeix la primera lliçó al curs {course_name}",
    "nudge.content.chapter_no_activity_d1.heading": "Els capítols ja són a punt",
    "nudge.content.chapter_no_activity_d1.body": "El curs {course_name} té capítols, però encara són buits. Una lliçó pot ser una pàgina de text, un vídeo, un qüestionari o el que encaixi amb el tema.",
    "nudge.content.chapter_no_activity_d1.cta": "Afegeix una lliçó",

    "nudge.content.activity_unpublished_d2.subject": "Les lliçons del curs {course_name} encara no són visibles",
    "nudge.content.activity_unpublished_d2.heading": "Les lliçons encara estan amagades",
    "nudge.content.activity_unpublished_d2.body": "Has escrit lliçons al curs {course_name}, però no n'hi ha cap de publicada, així que els estudiants veuen un curs buit. Publicar no bloqueja res; després pots continuar editant.",
    "nudge.content.activity_unpublished_d2.cta": "Publica les lliçons",

    "nudge.content.course_draft_d3.subject": "El curs {course_name} encara és un esborrany",
    "nudge.content.course_draft_d3.heading": "El curs {course_name} ja gairebé hi és",
    "nudge.content.course_draft_d3.body": "Has afegit lliçons al curs {course_name}, però encara no està publicat, així que ningú el pot obrir. No cal que estigui acabat; publicar només el fa visible, i després pots continuar editant.",
    "nudge.content.course_draft_d3.cta": "Publica'l",

    "nudge.content.course_draft_d10.subject": "El curs {course_name} fa temps que és un esborrany",
    "nudge.content.course_draft_d10.heading": "Segurament ja està a punt",
    "nudge.content.course_draft_d10.body": "El curs {course_name} fa més d'una setmana que està sense publicar. Rarament sembla que un curs estigui acabat; publicar-lo el fa visible, i pots continuar millorant-lo mentre la gent ja el llegeix.",
    "nudge.content.course_draft_d10.cta": "Publica'l",

    "nudge.content.thin_course_d5.subject": "Al curs {course_name} li aniria bé una mica més",
    "nudge.content.thin_course_d5.heading": "Ja hi ha una o dues lliçons",
    "nudge.content.thin_course_d5.body": "De moment, el curs {course_name} té un parell de lliçons. Els cursos solen funcionar millor amb unes quantes més, i la IA pot fer un esborrany de les següents a partir del que ja hi ha.",
    "nudge.content.thin_course_d5.cta": "Afegeix més lliçons",

    "nudge.content.assignment_no_submissions_d5.subject": "Encara no hi ha lliuraments a {org_name}",
    "nudge.content.assignment_no_submissions_d5.heading": "Ningú no ha lliurat res",
    "nudge.content.assignment_no_submissions_d5.body": "Has creat una tasca a {org_name}, però no hi ha cap lliurament. Val la pena comprovar que estigui publicada i que els estudiants puguin accedir al curs al qual pertany.",
    "nudge.content.assignment_no_submissions_d5.cta": "Revisa les tasques",

    # -- audience ----------------------------------------------------------
    "nudge.audience.published_no_members_d1.subject": "El curs {course_name} ja està publicat, però encara no hi ha ningú",
    "nudge.audience.published_no_members_d1.heading": "És hora de convidar algú",
    "nudge.audience.published_no_members_d1.body": "El curs {course_name} està publicat i a punt per llegir. L'organització {org_name} encara no té estudiants, així que el pas següent és convidar les persones per a qui l'has escrit.",
    "nudge.audience.published_no_members_d1.cta": "Convida estudiants",

    "nudge.audience.published_no_members_d7.subject": "El curs {course_name} encara no té estudiants",
    "nudge.audience.published_no_members_d7.heading": "Una setmana publicat i ningú no el llegeix",
    "nudge.audience.published_no_members_d7.body": "El curs {course_name} fa una setmana que està publicat i {org_name} encara no té estudiants. Pots convidar persones d'una en una, enganxar una llista o simplement compartir l'enllaç per unir-se.",
    "nudge.audience.published_no_members_d7.cta": "Convida persones",

    "nudge.audience.members_no_enrollment_d3.subject": "Els teus estudiants encara no han començat",
    "nudge.audience.members_no_enrollment_d3.heading": "S'han unit però no han obert res",
    "nudge.audience.members_no_enrollment_d3.body": "Hi ha gent que s'ha unit a {org_name}, però ningú ha començat cap curs. Un missatge curt amb un enllaç directe sol ser suficient; la majoria simplement no han trobat el camí.",
    "nudge.audience.members_no_enrollment_d3.cta": "Mostra els membres",

    "nudge.audience.share_public_page_d14.subject": "La pàgina del teu curs és pública: aquí tens l'enllaç",
    "nudge.audience.share_public_page_d14.heading": "Qualsevol persona amb l'enllaç la pot llegir",
    "nudge.audience.share_public_page_d14.body": "El curs {course_name} és públic, així que el pots compartir on vulguis sense que calgui convidar ningú abans. L'enllaç de sota és el que has d'enviar.",
    "nudge.audience.share_public_page_d14.cta": "Mostra la pàgina pública",

    "nudge.audience.stalled_learners_d14.subject": "Alguns estudiants s'han quedat a mig camí",
    "nudge.audience.stalled_learners_d14.heading": "Algunes persones s'han encallat",
    "nudge.audience.stalled_learners_d14.body": "Alguns estudiants de {org_name} van començar un curs i fa un parell de setmanes que no hi tornen. Sovint val la pena enviar-los un missatge o mirar on s'han aturat.",
    "nudge.audience.stalled_learners_d14.cta": "Fes un cop d'ull als estudiants",

    # -- monetization ------------------------------------------------------
    "nudge.monetization.course_limit_d1.subject": "Has fet servir tots els cursos del pla {plan_name}",
    "nudge.monetization.course_limit_d1.heading": "Has arribat al límit de cursos",
    "nudge.monetization.course_limit_d1.body": "L'organització {org_name} té el pla {plan_name} i ja fa servir tots els cursos que inclou. Si vols continuar creant, passar al pla {next_plan} elimina aquest límit.",
    "nudge.monetization.course_limit_d1.cta": "Mostra els plans",

    "nudge.monetization.member_limit_near.subject": "T'acostes al límit de membres del pla {plan_name}",
    "nudge.monetization.member_limit_near.heading": "Gairebé al límit de membres",
    "nudge.monetization.member_limit_near.body": "L'organització {org_name} s'acosta al nombre de membres que permet el pla {plan_name}. Passar al pla {next_plan} l'amplia, així ningú no es quedarà fora a mig registre.",
    "nudge.monetization.member_limit_near.cta": "Mostra els plans",

    "nudge.monetization.ai_credits_low.subject": "Gairebé has esgotat els crèdits d'IA",
    "nudge.monetization.ai_credits_low.heading": "Et queden pocs crèdits d'IA",
    "nudge.monetization.ai_credits_low.body": "L'organització {org_name} ha fet servir la major part dels crèdits d'IA inclosos al pla {plan_name}. El pla {next_plan} en té més, si la IA ja forma part de la teva manera de crear cursos.",
    "nudge.monetization.ai_credits_low.cta": "Mostra els plans",

    "nudge.monetization.upgrade_recap_d21.subject": "Què aportaria el pla {next_plan} a {org_name}",
    "nudge.monetization.upgrade_recap_d21.heading": "Has creat una cosa de debò",
    "nudge.monetization.upgrade_recap_d21.body": "L'organització {org_name} té cursos publicats i gent que els llegeix. El pla {next_plan} dona marge per créixer i algunes coses que el pla {plan_name} no inclou. Val la pena mirar-ho si penses ampliar.",
    "nudge.monetization.upgrade_recap_d21.cta": "Compara els plans",

    # -- dormancy ----------------------------------------------------------
    "nudge.dormancy.no_login_14d.subject": "Hi ha hagut poca activitat a {org_name}",
    "nudge.dormancy.no_login_14d.heading": "Han passat un parell de setmanes",
    "nudge.dormancy.no_login_14d.body": "No ha canviat res a {org_name} des de l'última vegada que hi vas entrar. Si tenies alguna cosa a mitges, continua exactament on la vas deixar.",
    "nudge.dormancy.no_login_14d.cta": "Obre el tauler",

    "nudge.dormancy.no_login_30d.subject": "Els teus cursos a {org_name} continuen aquí",
    "nudge.dormancy.no_login_30d.heading": "Han passat unes quantes setmanes",
    "nudge.dormancy.no_login_30d.body": "No ha canviat res mentre no hi eres: {org_name} i tot el que conté són exactament on ho vas deixar. Reprendre-ho només demana un clic.",
    "nudge.dormancy.no_login_30d.cta": "Obre el tauler",

    "nudge.dormancy.no_login_60d.subject": "Últim missatge per saber com va {org_name}",
    "nudge.dormancy.no_login_60d.heading": "Et deixem fer",
    "nudge.dormancy.no_login_60d.body": "Fa un parell de mesos que no hi ha activitat a {org_name}, així que, de moment, aquest és l'últim d'aquests correus. Tot el que has creat es manté tal com està, per a quan ho vulguis.",
    "nudge.dormancy.no_login_60d.cta": "Obre el tauler",

    "nudge.dormancy.winback_q.subject": "Novetats des de l'última vegada que vas entrar a {org_name}",
    "nudge.dormancy.winback_q.heading": "Algunes coses han canviat",
    "nudge.dormancy.winback_q.body": "Fa temps que no entres a {org_name}. El producte ha avançat força des d'aleshores, i tot el que has creat continua allà.",
    "nudge.dormancy.winback_q.cta": "Fes-hi un cop d'ull",

    # -- milestone ---------------------------------------------------------
    "nudge.milestone.first_course_published.subject": "El curs {course_name} ja està publicat",
    "nudge.milestone.first_course_published.heading": "Has publicat el teu primer curs",
    "nudge.milestone.first_course_published.body": "El curs {course_name} està publicat i es pot llegir. El pas següent que marca la diferència és tenir algú que el llegeixi, encara que només siguin una o dues persones per començar.",
    "nudge.milestone.first_course_published.cta": "Convida els primers estudiants",

    "nudge.milestone.first_learner_enrolled.subject": "Algú ha començat el curs {course_name}",
    "nudge.milestone.first_learner_enrolled.heading": "Ja tens el primer estudiant",
    "nudge.milestone.first_learner_enrolled.body": "Per primera vegada, algú ha començat un curs a {org_name}. Pots seguir com li va des del tauler.",
    "nudge.milestone.first_learner_enrolled.cta": "Mostra el progrés",

    "nudge.milestone.first_completion.subject": "Algú ha acabat un curs a {org_name}",
    "nudge.milestone.first_completion.heading": "Primera compleció",
    "nudge.milestone.first_completion.body": "Un estudiant ha completat un curs de cap a cap a {org_name}. Si vols celebrar-ho com cal, pots afegir un certificat o començar a crear el que vindrà després.",
    "nudge.milestone.first_completion.cta": "Obre el tauler",

    # -- reactivation ------------------------------------------------------
    "nudge.reactivation.opener.subject": "La teva acadèmia a {org_name} continua aquí",
    "nudge.reactivation.opener.heading": "Continua aquí, tal com la vas deixar",
    "nudge.reactivation.opener.body": "Ningú ha tocat {org_name} des de l'última vegada que hi vas entrar: tots els cursos, capítols i lliçons són on els vas deixar. Si ho vols reprendre, només cal un clic.",
    "nudge.reactivation.opener.cta": "Obre el tauler",
    "nudge.reactivation.whats_changed.subject": "Algunes coses han canviat a LearnHouse",
    "nudge.reactivation.whats_changed.heading": "Des de la teva última visita",
    "nudge.reactivation.whats_changed.body": "El producte ha avançat força mentre no hi havia activitat a {org_name}: l'editor, les eines de curs i la manera com els estudiants treballen el material s'han millorat de debò. Tot el que has creat continua funcionant exactament com abans.",
    "nudge.reactivation.whats_changed.cta": "Mostra les novetats",
    "nudge.reactivation.need_a_hand.subject": "Necessites un cop de mà per tornar a {org_name}?",
    "nudge.reactivation.need_a_hand.heading": "Hi ha alguna cosa que ho impedeix?",
    "nudge.reactivation.need_a_hand.body": "Si {org_name} s'ha aturat per algun motiu (alguna cosa confusa, alguna que faltava o simplement manca de temps), de veritat que ens agradaria saber-ho. Respon aquest correu i ens arribarà directament.",
    "nudge.reactivation.closing.subject": "Última nota sobre {org_name}",
    "nudge.reactivation.closing.heading": "Ho deixem aquí",
    "nudge.reactivation.closing.body": "Aquest és l'últim d'aquests correus. L'organització {org_name} es manté tal com està i res no caduca; si algun dia vols tornar, tot t'estarà esperant.",
    "nudge.reactivation.closing.cta": "Obre el tauler",
}
