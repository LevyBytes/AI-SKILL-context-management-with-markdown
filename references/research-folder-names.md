# Research folder names

Open when naming or finding a work's folder in the research store: its name from its title or chosen by meaning, its main subject and sub topic from OpenAlex's field and subfield or a custom field, or the ID from a DOI, arXiv ID, OpenAlex ID or web address that names its files; or when the study script notes a web page's address or stops because a stored page goes by the same one.

## Names from the work's own records

Each study, opinion or documentation page has its folder at `$RESEARCH/<studies, opinions or documentation>/<main subject>/<sub topic>/<name>/`, as [Research store](research-store.md) describes. The folder name carries no ID. The record inside, named by the ID, identifies the work and its source and keeps the name, so a rebuilt store gets the same layout:

- `<name>` is the work's main title made simple, true to the work and different enough that no two folders collide. The study script takes the title (arXiv's when the ID is the arXiv ID; the page's `og:title`, headline or title for a web page; OpenAlex's otherwise) without a subtitle after `: `, but keeps a notice prefix such as `Correction:` together with what it introduces. A web page's title also loses the parts, split at ` | ` or a spaced dash, that only name its site. The title's ASCII words, in lowercase, without filler words (articles, conjunctions, prepositions, possessives, forms of be and do, demonstratives) or a word that repeats the word just before it, joined by `-`, give the name, such as `valuable-virality` or `giant-panda`.
- A title that gives more than 5 words, no ASCII words, or a name that another work's folder in any tree already has, stops the script until `--name` gives a name of at most 5 words that names the work by meaning: its subject and finding rather than a cut title, such as `pollinator-sound-sweetens-nectar` for a study titled "Flowers respond to pollinator sound within minutes by increasing nectar sugar concentration". Name a work by meaning also when its main title alone says nothing about it, such as `counterfactual-explanation-directionality` for "For Better or Worse: The Impact of Counterfactual Explanations' Directionality on User Behavior". The record keeps the name and its basis, `title` or `given`.
- `<id>` names the record and the work's files: `<id>.study.json`, `<id>.pdf` and `SUMMARY_<id>.md`. It is the work's most reliable identifier: its DOI, when it has one other than arXiv's own, in lowercase with `/` as `_`; otherwise its arXiv ID without the version, with `/` as `_` for an ID in the old style, such as `hep-th_9901001`; otherwise its OpenAlex work ID, such as `W4236726206`. A DOI names the published version, so it comes before the preprint's arXiv ID.
- A web page's `<id>` is its host without `www.` and with `.` as `-`, then `-` and the first 12 hexadecimal characters of the SHA-256 of its address, such as `bas-ac-uk-cdaef1bc71f6`. The address, chosen as [A web page's address](#a-web-pages-address) describes, is written with `https`, without a fragment or tracking parameters (`utm_*`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`), with its query parameters sorted and without a trailing `/`.

A YouTube video's folder, `$RESEARCH/YouTube/<channel-slug>/<name>/`, carries no ID either: the transcript files inside, `<video-id>.generated.json` and the rest, identify the video. Its `<name>` follows the same word rules and the limit of 5 words, unique across `$RESEARCH/YouTube/`, and comes from the title's words before its first ` | `, spaced dash or ` :: `; a colon in a video title often introduces the point, so the words after it stay. [Self-improvement research](self-improvement-research.md) gives the transcript script's `--name` and `--channel-name`.

OpenAlex assigns topics with a model and a score, so a later fetch can classify a work differently. The study script therefore looks a work up by each of its IDs, in every tree, before choosing a folder, and a stored work keeps its field and name: the record written the first time fixes its folder.

## A web page's address

A page can declare its own address, in its canonical link or else its `og:url`. A site can fill that in wrongly, with a placeholder such as `https://REPLACE_ME/`, an internal host or one address on every page, and two pages would then count as one work. So the study script uses the declared address only when it is on the host the page was served from, ignoring `www.`, and is not the site's front page declared by another page. Otherwise it uses the address that served the page, and prints a note. For a page saved earlier, whose file `--page` names, that is the address given as the work's ID.

A stored page is replaced only by a page from the address the stored one came from. When a page from another address goes by the same address, the script stops before writing anything, with `--plan` too, and names both. Compare the two pages, then choose:

- `--page-address declared` when they are the same page: this one replaces the stored one. It also accepts a declared address on another host that you know to be the page's own.
- `--page-address served` when they are two pages: this one is saved under the address it came from.

A page stored earlier under a declared address that the script would refuse now keeps that address, and a note says so. When the address is wrong, save the page again with `--page-address served`: its record, page and summary, body included, move to the ID of its own address, in the same folder.

## Main subject and sub topic

- The field is two folders. The main subject is the discipline that covers the work's [OpenAlex field](https://api.openalex.org/fields), and fields of one discipline share it. The sub topic is the work's [OpenAlex subfield](https://api.openalex.org/subfields), one of 252. The study script's `FIELD_SUBJECTS` and `SUBFIELD_TOPICS` tables give every folder, keyed by OpenAlex's IDs, and the record keeps the field and subfield names. OpenAlex classifies preprints and journal articles in one list, while arXiv's categories cover only arXiv, and Crossref records carry no subject.
- Each name is shortened by meaning, never cut off, to at most two words joined by `_`. Words the main subject already says are dropped, so Cognitive Neuroscience is `neuroscience/cognitive`, and a subfield left with no words, such as Pharmaceutical Science or a General subfield, is `general`. A list keeps the term that covers the others: Earth and Planetary Sciences is planetary sciences, because earth is part of planetary. Two terms that both fit, where neither covers the other, both stay, as in `materials_science/ceramics_composites`. Shorten any later name the same way and add it to the tables.
- When the source has no OpenAlex topic, as for every web page, give a custom field, `<main subject>/<sub topic>`, each one or two words of lowercase ASCII letters and digits joined by `_`, at most 32 characters, such as `computer_science/software`; take both from the tables when one fits. An OpenAlex subfield's slug, such as `space-and-planetary-science`, uses that subfield's folder.

| OpenAlex field | Main subject | Reduction |
| --- | --- | --- |
| Agricultural and Biological Sciences; Biochemistry, Genetics and Molecular Biology; Immunology and Microbiology | `biology` | All three are branches of biology; their subfields tell them apart. |
| Arts and Humanities | `humanities` | The arts are among the humanities. |
| Business, Management and Accounting | `business` | Management and accounting are business disciplines. |
| Chemical Engineering; Engineering | `engineering` | Chemical engineering is a branch of engineering. |
| Earth and Planetary Sciences | `planetary_sciences` | Earth is part of planetary. |
| Economics, Econometrics and Finance | `economics` | Econometrics and finance are branches of economics. |
| Pharmacology, Toxicology and Pharmaceutics | `pharmaceutical_sciences` | The pharmaceutical sciences cover all three. |
| Physics and Astronomy | `physics` | Astronomy is studied as astrophysics, one of the field's subfields. |
| Computer Science; Decision Sciences; Environmental Science; Health Professions; Materials Science; Social Sciences | The two words, such as `computer_science` | Two words. |
| Chemistry; Dentistry; Energy; Mathematics; Medicine; Neuroscience; Nursing; Psychology; Veterinary | The name in lowercase, such as `chemistry` | One word. |

Most sub topics follow the rule directly, such as `planetary_sciences/space`, `biology/virology` and `social_sciences/ergonomics`. These needed a judgment of which term covers the others:

| OpenAlex subfield | Folder | Reduction |
| --- | --- | --- |
| Ecology, Evolution, Behavior and Systematics | `biology/ecology_evolution` | Ecology and evolutionary biology is the discipline that holds behavior and systematics. |
| Applied Microbiology and Biotechnology | `biology/biotechnology` | Applied microbiology is a biotechnology, so it shares Biotechnology's folder. |
| History and Philosophy of Science | `humanities/science_studies` | Science studies takes in both the history and the philosophy of science. |
| Organizational Behavior and Human Resource Management | `business/organizations` | Both study people in organizations. |
| Tourism, Leisure and Hospitality Management | `business/tourism` | The tourism industry takes in leisure and hospitality. |
| Fluid Flow and Transfer Processes | `engineering/transport_phenomena` | Transport phenomena is chemical engineering's name for fluid flow and heat and mass transfer. |
| Safety, Risk, Reliability and Quality | `engineering/safety_reliability` | Safety covers risk, and reliability is quality kept over time. |
| Computer Vision and Pattern Recognition | `computer_science/pattern_recognition` | Computer vision is pattern recognition on images. |
| Economics and Econometrics | `economics/econometrics` | The main subject's word drops; the subfield also holds general economics. |
| Management, Monitoring, Policy and Law | `environmental_science/governance` | Environmental governance takes in management, monitoring, policy and law. |
| Electronic, Optical and Magnetic Materials | `materials_science/functional` | Functional materials are chosen for those properties. |
| Algebra and Number Theory | `mathematics/algebra` | Much of number theory is studied through algebra. |
| Theoretical Computer Science | `mathematics/computation` | Its subject is the theory of computation. |
| Orthopedics and Sports Medicine | `medicine/orthopedics` | Sports medicine treats mostly musculoskeletal injuries. |
| Atomic and Molecular Physics, and Optics | `physics/atomic_optics` | Molecular physics extends atomic physics. |
| Neuropsychology and Physiological Psychology | `psychology/physiological` | Physiological psychology takes in neuropsychology. |
| Geography, Planning and Development | `social_sciences/geography` | Planning and development are studied as applied geography. |
