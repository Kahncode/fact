# Classic code quality metrics: what the evidence says they predict

Scope: what research and well-documented industry practice say about classic code quality metrics (complexity, size, coupling, duplication, change history, composite indexes), and which of them predict defects, maintenance cost or productivity. Context: a ~60k-line Python + TypeScript monorepo written mostly by AI agents.

Method note: arxiv.org could not be fetched from this session (network block), so arXiv findings come from abstracts and search snippets, not full texts. Items marked "(not verified this session)" come from background knowledge with a known primary URL; check them before quoting.

## 1. Cyclomatic vs cognitive complexity, and the size confound

### Takeaway
Cognitive Complexity is the only code-based metric with a pooled validation against comprehension data. It correlates modestly with comprehension *time* and *subjective* difficulty, but not reliably with correctness. Cyclomatic complexity, like most structural metrics, mostly measures size: once you control for LOC, much of its (and the CK metrics') predictive power goes away. Whether size explains *everything* differs from one study and system to the next.

### Cited Findings
- Muñoz Barón, Wyrich & Wagner (ESEM 2020) pooled about 24,000 understandability evaluations of 427 code snippets taken from earlier studies. Cognitive Complexity correlated positively with comprehension time and subjective understandability ratings. Results were mixed for the correctness of comprehension tasks and for physiological measures. The authors call it "the first validated and solely code-based metric" that reflects *at least some aspects* of understandability. — [arXiv:2007.12520](https://arxiv.org/abs/2007.12520); [Univ. Stuttgart summary](https://www.iste.uni-stuttgart.de/news/Validation-of-the-Cognitive-Complexity-Metric-for-Code-Comprehension)
- Lenarduzzi et al. (2023) found that neither McCabe's cyclomatic complexity nor Cognitive Complexity predicts understandability as junior developers perceive it. — [arXiv:2303.07722](https://arxiv.org/abs/2303.07722)
- Origin of SonarQube's default threshold of 15 for Cognitive Complexity: the team started at 10 (borrowed from cyclomatic complexity), found it "noisy" on open-source projects, and raised it until the results felt comfortable. G. Ann Campbell (SonarSource) says there is no scientific formula behind it. C, C++ and Objective-C default to 25 because developers there "have a higher tolerance". — [SonarSource community, S3776 default](https://community.sonarsource.com/t/s3776-reason-for-the-current-default-value-of-15/127103)
- The Cognitive Complexity white paper is SonarSource's own. It was published at TechDebt '18 as "Cognitive Complexity: An Overview and Evaluation" (Campbell). The white paper's own evaluation consists of rule acceptance on open-source projects, not defect data. — [SonarSource white paper](https://www.sonarsource.com/resources/cognitive-complexity/)
- El Emam, Benlarbi, Goel & Rai (IEEE TSE 27(7), 2001, pp. 630–650): prior validation studies of OO metrics did not allow for class size. The authors "demonstrate a strong size confounding effect and question the results of previous object-oriented metrics validation studies." — [TSE index record](https://ftp.math.utah.edu/pub/tex/bib/idx/ieeetranssoftweng2000/27/7/630_650.html)
- Zhou et al. (TOSEM 2014) confirm that the class-size confound exists in general, and propose linear-regression adjustment to remove it. — [doi:10.1145/2556777](https://doi.org/10.1145/2556777)
- Tahir & Xiao (EMSE 2021) replicated the question and found weaker, inconsistent evidence. They "cannot confirm if size is actually the reason" for most OO metric/defect relationships, and the effect depends on the system. — [Tahir & Xiao, EMSE 2021 PDF](https://www.massey.ac.nz/~wwseag/files/EMSE21_sizeMatter_Tahir.pdf); [arXiv:2106.04687](https://arxiv.org/abs/2106.04687)
- Gil & Lalouche (EMSE 2017, "On the correlation between size and metric validity"): with non-parametric transformations, a metric's validity can be predicted from its correlation with size, with R² "at times as high as 0.97". Size is offered as an alternative explanation for metric validation. — [Bohrium abstract record](https://www.bohrium.com/paper-details/on-the-correlation-between-size-and-metric-validity/813126354345132033-2499); companion paper "When do software complexity metrics mean nothing?" in JOT 15(1), 2016 — [dblp](https://dblp1.uni-trier.de/rec/journals/jot/GilL16.html)
- A later study notes that most CK metrics lose their association with fault-proneness after controlling for class size. — [Chowdhury, Holmes et al., EMSE 2022 preprint](https://www.cs.ubc.ca/~rtholmes/papers/emse_2022_chowdhury_preprint.pdf)

### Inferences
- If the team measures cyclomatic complexity *and* LOC, they largely measure the same thing twice. Any metric dashboard should report size-normalised or size-controlled values, or accept that "complex" mostly means "big".
- Cognitive Complexity is a reasonable proxy for *how long a human takes to read a function*. That is relevant to reviewing agent-written code, but the evidence for it predicting defects is weak or absent.
- Thresholds (10, 15, 25) are calibrated on noise and taste, not on outcome data.

### Gaps
- No study found that validates Cognitive Complexity against *defects* (as opposed to comprehension) with a size control.
- Gil & Lalouche's full text was not retrieved. The R² figure comes from the abstract.

## 2. Function and file size thresholds: where they come from, and is there a Goldilocks curve?

### Takeaway
Bigger units carry more defects and more changes in absolute terms. The evidence supports "smaller is better, continuously", not a magic cutoff. Common thresholds (McCabe 10, 50 statements, 300/500/1000-line files) are conventions or tool defaults. Hatton's U-shaped "Goldilocks" curve, where very small components are also worse, is widely regarded as a statistical artifact.

### Cited Findings
- McCabe's "A Complexity Measure", IEEE TSE SE-2(4), Dec 1976, defined cyclomatic complexity. The "split modules over 10" advice is usually attributed to McCabe. NIST SP 500-235 (Watson & McCabe, 1996) says 10 "has significant supporting evidence, but limits as high as 15 have been used successfully", and that the exact limit "remains somewhat controversial". — [NIST Structured Testing](https://www.nist.gov/publications/structured-testing-testing-methodology-using-cyclomatic-complexity-metric-0); [Microsoft Learn quoting it](https://learn.microsoft.com/en-us/visualstudio/code-quality/code-metrics-cyclomatic-complexity); [McCabe 1976 PDF](https://www.cs.mtsu.edu/~untch/6050/private/McCabe1976.pdf)
- Pylint defaults: `max-statements=50`, `max-branches=12`, `max-module-lines=1000`, `max-args=5`. Ruff's `C901` (mccabe) defaults `max-complexity` to 10. These are tool conventions with no cited outcome study (not verified this session). — [pylint options](https://pylint.readthedocs.io/en/stable/user_guide/configuration/all-options.html); [ruff mccabe settings](https://docs.astral.sh/ruff/settings/#lint_mccabe_max-complexity)
- Practitioner advice on method length "vary greatly: between 5-15 lines, 50 lines, and 100-200 lines". Chowdhury, Holmes & Uddin studied about 785K Java methods from 49 open-source projects. Method length relates to change- and bug-proneness. Thresholds derived with Alves et al.'s benchmark method put "small" at 24 SLOC or less and "very large" at 64 SLOC or more. — [Chowdhury et al., MSR 2022](https://www.cs.ubc.ca/~rtholmes/papers/msr_2022_chowdhury.pdf); [arXiv:2205.01842](https://arxiv.org/abs/2205.01842)
- The same group's later paper (EMSE 2022, "Revisiting the debate: are code metrics useful for measuring maintenance effort?") argues that size explains most of what other metrics capture (title and abstract only, not verified in detail this session). — [EMSE 2022 preprint](https://www.cs.ubc.ca/~rtholmes/papers/emse_2022_chowdhury_preprint.pdf)
- Hatton (1997, "Re-examining the fault density v. component size connection") proposed that medium-sized components are proportionately more reliable than large or small ones: the "Goldilocks conjecture", a U-shaped curve. — [Hatton's site](https://www.leshatton.org/statmech_0707.html); [course slide summary](https://courses.cs.washington.edu/courses/csep503/01wi/lectures/class10/tsld005.htm)
- El Emam et al. ("The optimal class size for object-oriented software", TSE 2002) found a simple continuous relationship between class size and faults, with no threshold effect. They conclude that claims of an optimal size, and of small components having higher defect density, come from a mathematical artifact (dividing defects by size, which inflates density for small units). — [Bell Labs record](https://www.nokia.com/bell-labs/publications-and-media/publications/the-optimal-class-size-for-object-oriented-software/); [ehealthinformation.ca PDF](https://www.ehealthinformation.ca/web/default/files/wp-files/1074.pdf)
- Derek Jones (2020) calls the U-shaped defect-density folklore debunked, pointing to Koru & El Emam's work on relative defect proneness. — [SystemSafety list post](https://lists.techfak.uni-bielefeld.de/pipermail/systemsafety/2020-October/005465.html)
- Not unanimous: Syer et al. (TSE 2014) say there is "not been a consensus on the functional form of the size-defect relationship". — [Syer et al., TSE 2014](https://swag.uwaterloo.ca/assets/other/papers/syer-tse-2014.pdf)

### Inferences
- A 50-line function limit or a 300-line file limit is defensible as a *readability and review* convention. It is not supported as an empirically optimal point. The research supports pressure toward smaller units, with diminishing returns, rather than any specific number.
- Defect *density* (defects/LOC) is a misleading target: it rewards large files. Absolute defects or change-proneness per unit is the outcome that matters.
- For AI-written code, hard size caps can be gamed by splitting a function mechanically into helpers that are only ever called once. That lowers per-function size while raising coupling and indirection (Goodhart; see section 7).

### Gaps
- No study found that ties a specific *file/module* line threshold (300, 500, 1000) to outcomes.
- No Python-specific or TypeScript-specific size/defect study was found. Nearly all the data is Java or C/C++.

## 3. Coupling and cohesion

### Takeaway
Coupling (CBO, fan-in/fan-out, dependency-network measures) is among the more consistent static predictors of fault-proneness, but it too correlates with size, and its measurement is not standardised. Martin's instability/abstractness and "no dependency cycles" are design heuristics with thin direct defect evidence. Cohesion metrics (LCOM) have the weakest record.

### Cited Findings
- Gyimóthy, Ferenc & Siket (TSE 2005, Mozilla): among the CK metrics, CBO was the best single predictor of class fault-proneness; DIT and NOC were weaker. — [Brunel review citing it](https://bura.brunel.ac.uk/bitstream/2438/23034/1/FullText.pdf)
- CBO has no agreed implementation. Different tools compute different values, which undermines pooling results across studies. — [Child, Rosner & Counsell, JSS 2019](https://openresearch.lsbu.ac.uk/item/867v3)
- Briand, Wüst et al. (ICSE 1999) define CBO as coupling to other classes, inheritance included, and stress that quality models "must be developed locally". — [Briand et al., ICSE 1999](https://www.cs.colostate.edu/~cs514dl/2019fa/more_discussions/briandICSE99.pdf)
- Coupling theory is well developed but has had little impact on industrial tooling. — [Nicolaescu et al., SAM 2015](https://swc.rwth-aachen.de/docs/2015_SAM_Nicolaescu.pdf)
- Zimmermann & Nagappan (ICSE 2008, Windows Server 2003): network measures on the dependency graph predicted post-release defects better than complexity metrics, raising recall by about 10 points (not verified this session). — [Microsoft Research](https://www.microsoft.com/en-us/research/publication/predicting-defects-using-network-analysis-on-dependency-graphs/)
- Nagappan & Ball also combined dependencies with churn to explain failures in Windows. — [Microsoft Research, "Explaining failures using software dependences and churn metrics"](https://www.microsoft.com/en-us/research/?p=152919)

### Inferences
- For a Python monorepo with enforced package boundaries (import-linter), the most useful coupling signals are probably import-graph fan-in/fan-out per module and *change coupling* (section 5), not CK class metrics designed for Java.
- The evidence that dependency cycles cause defects is mostly architectural reasoning, not outcome data. Forbidding cycles is cheap insurance, not a measured win.

### Gaps
- No meta-analysis of CBO effect sizes with size control was retrieved. Radjenović et al.'s 2013 systematic review (IST) is reputed to rank OO and process metrics, but it was not found in this session.
- No outcome studies found for Martin's instability/abstractness ("main sequence" distance).

## 4. Code duplication / clones

### Takeaway
Clones are not uniformly harmful. The harm is concentrated in *inconsistent* changes to clones: when only one copy of a duplicated fragment is fixed or changed, roughly half of the unintentional inconsistencies were faults in Juergens et al.'s study. Clone *percentage* is a weak target; inconsistently-changed clones are a strong signal.

### Cited Findings
- Juergens, Deissenboeck, Hummel & Wagner (ICSE 2009, pp. 485–495) studied commercial and open-source systems. They manually inspected about 900 clone groups and discussed over 700 inconsistent clone groups with the systems' developers. They found inconsistent changes to clones "very frequent" and identified "a significant number of faults induced by such changes". Their poster summary: "Every second unintentional inconsistency constitutes a fault." — [arXiv:1701.05472](https://arxiv.org/abs/1701.05472); [ICSE poster](https://www.cs.uoregon.edu/events/icse2009/images/postPosters/Do%20Code%20Clones%20Matter.pdf); [TUM record](https://portal.fis.tum.de/en/publications/do-code-clones-matter/)
- Wagner et al.'s later replication on inconsistent clones and faults: 17% of type-3 clones contained faults. — [arXiv:1611.08005](https://ar5iv.labs.arxiv.org/html/1611.08005)
- Kapser & Godfrey ("'Cloning considered harmful' considered harmful", WCRE 2006 / EMSE 2008) document legitimate cloning patterns, for example templating and forking for stability (not verified this session). — [EMSE 2008](https://link.springer.com/article/10.1007/s10664-008-9076-6)

### Inferences
- For agent-written code, duplication is a likely failure mode: agents re-implement rather than reuse. The research suggests tracking *change coupling between near-duplicates*, or flagging a change that touches one clone of a group but not the others, rather than a global duplication percentage.

### Gaps
- Exact per-system percentages from Juergens et al. were not retrievable cleanly.
- No study found on clone harm specifically in LLM-generated code (outside this topic's scope; other researchers may cover it).

## 5. Change history (process) metrics: churn, hotspots, change coupling, ownership

### Takeaway
This is the strongest body of evidence. Process metrics (churn, number of changes, number of authors, recent activity) predict defects better than static code metrics, transfer better across projects, and are less stagnant. Normalized ("relative") churn beats absolute churn. Ownership effects are robust at Microsoft but did not replicate in several open-source studies, where size dominated.

### Cited Findings
- Nagappan & Ball (ICSE 2005), on Windows Server 2003 → SP1: absolute churn measures are poor predictors of defect density. Relative churn (normalised by LOC, file count and similar) is highly predictive. The churn suite discriminated fault-prone from non-fault-prone binaries with 89.0% accuracy (a classification accuracy, not a density measure). — [Microsoft Research](https://microsoft.com/en-us/research/?p=151819); [PDF](https://www.st.cs.uni-saarland.de/edu/recommendation-systems/papers/ICSE05Churn.pdf)
- Rahman & Devanbu (ICSE 2013, 85 releases of 12 large OSS projects): code metrics are "generally less useful than process metrics for prediction". Process metrics were significantly better across learners and more portable across projects. Code metrics show "high stasis": the same large, less defect-dense files keep getting flagged, which makes the models less cost-effective. — [ICSE 2013 page](https://2013.icse-conferences.org/content/how-and-why-process-metrics-are-better.html); [It Will Never Work in Theory review](https://neverworkintheory.org/2013/07/07/how-and-why-process-metrics-are-better.html)
- Majumder et al. (2020) replicated this at scale (722,471 commits, 700 GitHub projects): process metrics are still better defect predictors than product metrics. — [arXiv:2008.09569](https://arxiv.org/abs/2008.09569)
- D'Ambros, Lanza & Robbes (MSR 2010; EMSE 17(4–5), 2012) published a public benchmark comparing bug prediction approaches (change metrics, churn of source-code metrics, entropy of changes, CK metrics). Some approaches were statistically better than others, but external validity remains open. — [MSR 2010 PDF](https://www.inf.unibz.it/~rrobbes/p/MSR2010-comparison.pdf); [EMSE 2012](https://link.springer.com/content/pdf/10.1007/s10664-011-9173-9.pdf)
- Bird, Nagappan, Murphy, Gall & Devanbu (ESEC/FSE 2011, Windows Vista and Windows 7): after controlling for known quality factors, binaries with more *minor contributors* had more pre- and post-release failures. Minor contributor count correlated more strongly with failures than any other metric Microsoft collected for Vista. The top owner's share had a smaller protective effect. The paper won the FSE 2021 Test of Time award. — [Microsoft Research](https://www.microsoft.com/en-us/research/?p=161465); [It Will Never Work in Theory](https://neverworkintheory.org/2011/09/05/dont-touch-my-code.html)
- Replication at Microsoft (Greiler, Herzig & Czerwonka, MSR 2015, across Office, Windows, Office365 and Exchange) confirmed that ownership correlates with quality. — [MSR 2015 PDF](https://microsoft.com/en-us/research/wp-content/uploads/2015/05/MSR-2015-Source-Code-Ownership-IEEE_camera-ready.pdf)
- Contradicted in open source: Foucault, Falleri & Blanc (EASE 2014; IST 2015) studied 7 FLOSS projects. Fault-proneness "seems to be much more influenced by module size than by ownership", and they observed no significant correlation between ownership metrics and post-release bugs. — [EASE 2014](https://se.labri.fr/a/EASE14-foucault/); [HAL, IST 2015](https://hal.archives-ouvertes.fr/hal-01433069/file/main.pdf)
- Hotspots (Tornhill, *Your Code as a Crime Scene*): prioritise files that are both complex and frequently changed. This combines process and product metrics; its practical support comes largely from the churn literature above plus CodeScene's own studies (section 6) (not verified this session). — [Pragmatic Bookshelf](https://pragprog.com/titles/atcrime2/your-code-as-a-crime-scene-second-edition/)

### Inferences
- Ownership and minor-contributor metrics need reinterpreting for a repository written mostly by AI agents. "Author" is no longer a person with accumulated knowledge, so the Bird et al. mechanism (expertise dispersion) may not transfer. Number of distinct *runs/tasks* touching a file, or number of *human reviewers*, may be closer analogues; this is untested.
- Churn and hotspots are cheap to compute from git and are the best-supported defect predictors. In an agent-written repo, churn is also an indicator of rework (code rewritten soon after it was written).
- Change coupling (files that change together without an import relation) directly detects hidden coupling and missed clone updates.

### Gaps
- No direct peer-reviewed validation of Tornhill's specific hotspot formula (complexity × change frequency) as distinct from churn alone was found.
- No evidence was found on whether process metrics keep their predictive power when most commits are machine-generated.
- Hassan's change-entropy work (ICSE 2009) was not retrieved.

## 6. CodeScene "Code Health" and "Code Red" (Tornhill & Borg 2022)

### Takeaway
Code Red reports large effects: about 15× more defects and 124% longer task time in "Red" code. It is peer reviewed (TechDebt 2022), but the authors are CodeScene's founder and a collaborator, the metric is proprietary, and file size is likely a large confounder. A 2024 follow-up by the same group found a less clean relationship. Treat the direction as plausible and the magnitudes as vendor-reported.

### Cited Findings
- Code Red studied 39 proprietary production codebases and activity in 30,737 files. Low-quality ("Alert"/Red) code had about 15× more defects than healthy code. Resolving Jira issues took 124% longer in Red code and 78% longer in Warning code. Time variance was much higher, with maximum cycle times reported about 9× longer. Peer reviewed and published at the International Conference on Technical Debt 2022, pp. 11–20. — [arXiv:2203.04374](https://arxiv.org/abs/2203.04374); [Lund University record](https://lup.lub.lu.se/record/8bb73d96-6684-4272-929c-73e2a79f130b); [CodeScene white paper](https://codescene.com/hubfs/web_docs/Business-impact-of-code-quality.pdf)
- Follow-up (Borg, Tornhill et al., 2024, "Increasing, not Diminishing: Investigating the Returns of Highly Maintainable Code"): the overall trend is faster development at higher Code Health, but "the highest Time-in-Development is not observed for the lowest levels of Code Health". The relationship is not monotonic at the bottom. — [arXiv:2401.13407](https://arxiv.org/abs/2401.13407)
- The widely repeated "23–42% of developer time wasted on technical debt" figure comes from secondary coverage such as InfoQ, which attributes it to other research. It is not from Code Red itself. — [InfoQ article](https://www.infoq.com/articles/business-impact-code-quality)

### Inferences
- Credibility concerns: (1) conflict of interest, since the vendor's founder is an author; (2) Code Health is a proprietary aggregate of smells that includes size-related ones (large methods, complex methods, low cohesion), so the size confound of section 1 likely applies; (3) observational, with no control for task difficulty or developer; (4) "15× defects" is reported per file and probably not normalised to size or change frequency. These are inferences from the paper's design as summarised; the full text was not read here.
- Still, its direction agrees with the independent churn and size literature: big, complex, frequently-changed files cost more.

### Gaps
- Full text of Code Red not read (arXiv blocked), so its exact controls for size and defect normalisation are unverified.
- No independent (non-CodeScene) replication of Code Health's predictive power was found.

## 7. Maintainability Index, and practical guidance (ratchets, trends, Goodhart)

### Takeaway
The Maintainability Index is a 1990s regression formula, reused uncalibrated, averaged in ways that hide problems, and largely a function of LOC. Experts advise using LOC directly instead. Practice-oriented sources favour local calibration, trends and ratchets (no new violations, no regression) over absolute universal thresholds, because thresholds are arbitrary and metrics used as targets get gamed.

### Cited Findings
- Van Deursen (2014): there is no clear explanation for the MI formula. Vendors reused the 1994 coefficients "without any recalibration". Visual Studio uses a variant with arbitrary thresholds, and averaging hides bad parts. Developers are "most likely… better off looking at lines of code". — [avandeursen.com](https://avandeursen.com/2014/08/29/think-twice-before-using-the-maintainability-index/)
- Other critiques of MI: Heitlager et al. 2007 and Welker 2001 are cited in a maintainability-models review. — [arXiv:2003.00447](https://arxiv.org/abs/2003.00447)
- Quality models "must be developed locally": quality does not follow universal laws. — [Briand et al., ICSE 1999](https://www.cs.colostate.edu/~cs514dl/2019fa/more_discussions/briandICSE99.pdf)
- Benchmark-derived thresholds (Alves, Ypma & Visser, ICSM 2010) derive cutoffs from the distribution of a metric across a corpus of systems, not from outcome data; Chowdhury et al. apply that method. — [Chowdhury et al., MSR 2022](https://www.cs.ubc.ca/~rtholmes/papers/msr_2022_chowdhury.pdf)
- SonarQube's own threshold for its flagship metric was tuned by eye to reduce noise. — [SonarSource community](https://community.sonarsource.com/t/s3776-reason-for-the-current-default-value-of-15/127103)
- Code metrics are static ("high stasis"), so snapshot-based models keep flagging the same files. Changes over time carry more information. — [It Will Never Work in Theory on Rahman & Devanbu](https://neverworkintheory.org/2013/07/07/how-and-why-process-metrics-are-better.html)

### Inferences
- Ratchets and baselines (SonarQube's "Clean as You Code" new-code gate is the best-known industrial form; ratcheting tools such as betterer for TS or baseline files for linters) fit the evidence better than absolute caps: they block regressions without forcing mass refactors aimed at an arbitrary number.
- Goodhart's law risk is acute with AI agents. An agent told "no function over 50 lines" will satisfy the rule literally, by splitting into single-use helpers or moving code into new files, which can raise coupling and indirection. Rules on size should be paired with process signals (churn, rework, change coupling) that are harder to game. Hold the metric as a review prompt, not a hard pass/fail, unless it is cheap and has little gaming surface.
- A defensible measurement set given this evidence: (1) size (LOC per function/file) as the dominant structural signal; (2) cognitive complexity as a readability and review-cost proxy; (3) churn, rework rate and hotspots from git as the main defect predictors; (4) change coupling and inconsistent-clone detection; (5) import-graph fan-in/fan-out and cycle checks as design hygiene. Report trends per module; gate only on regressions.

### Gaps
- No controlled study found showing that ratchet- or baseline-based gating improves outcomes compared with absolute thresholds; the support is practitioner consensus and reasoning.
- No peer-reviewed study found on metric gaming by AI coding agents specifically.
