%%
%% This is file `g-brief2.cls',
%% generated with the docstrip utility.
%%
%% The original source files were:
%%
%% g-brief.dtx  (with options: `class2')
%% 
%% =======================================================================
%% 
%% Copyright (C) 1991-2003 Michael Lenzen.
%% 
%% For additional copyright information see further down in this file.
%% 
%% This file is part of the G-BRIEF package.
%% -----------------------------------------------------------------------
%% 
%% It may be distributed under the terms of the LaTeX Project Public
%% License (LPPL), as described in lppl.txt in the base LaTeX distribution.
%% Either version 1.1 or, at your option, any later version.
%% 
%% The latest version of this license is in
%% 
%%          http://www.latex-project.org/lppl.txt
%% 
%% LPPL Version 1.1 or later is part of all distributions of LaTeX
%% version 1999/06/01 or later.
%% 
%% 
%% Error reports in case of UNCHANGED versions to
%% 
%%                            <lenzen@lenzen.com>
%%                            <m.lenzen@t-online.de>
%% 
%% 
%% =======================================================================
%% 
%% MODIFIED VERSION - this is NOT the original g-brief2.cls.
%% 
%% This file was modified for IMS, an invoice management system, and is
%% distributed as part of it. Like the original, it may be distributed
%% under the terms of the LPPL, version 1.1 or any later version.
%% 
%% The author of the original provides no support for this version: do
%% not send error reports for this file to the addresses above, report
%% them to the IMS project.
%% 
%% The unmodified G-BRIEF package is available from CTAN:
%% 
%%          https://ctan.org/pkg/g-brief
%% 
%% Changes to the original (G-BRIEF 4.0.3 of 2019/03/14); where a
%% change is local, a comment starting with "IMS:" marks it in the code:
%% 
%%  - footer: block labels without the trailing colon, set in bold small
%%    caps; a combined contact block (\KontaktZeileA ... \KontaktZeileF,
%%    \kontakttext) replaces the separate phone and internet blocks;
%%    \ZeilenLabel aligns the labels within a block in one column
%%  - header: the first two name lines (\NameZeileA, \NameZeileB) are
%%    printed right-aligned beside the name, in small caps or, with
%%    \klassisch, slanted; the separator rule is wider
%%  - \InfoBlock: a free-form block to the right of the address window
%%  - \fussueberall: the footer on every page instead of the first only
%%  - babel: the default language is "german" and babel is loaded with
%%    provide=*
%% 
%% =======================================================================
%% 
%% 
\def\filedate{2019/03/14}
\def\fileversion{4.0.3}
\def\filedate{2008/07/15}
\def\fileversion{4.0.2}
\def\filename{g-brief2.cls}
\NeedsTeXFormat{LaTeX2e}[2001/06/01]

% IMS: the class identifies itself as modified (LPPL 1.3c, clause 6a)
\ProvidesClass{g-brief2}[\filedate\space v\fileversion\space g-brief2 class, modified for IMS]

\IfFileExists{ifthen.sty}
  {\RequirePackage{ifthen}}
  {\ClassError{g-brief2}
    {LaTeX2e not complete installed or out of date !!!}
    {Get current LaTeX2e !!!}}

\newdimen\VorschubH
\newdimen\VorschubV
\VorschubH = 0.0mm
\VorschubV = 0.0mm

\def\sprache{german}% IMS: ini name (babel >= 26 rejects ngerman with provide=*)
\def\adresstext{Adresse}
\def\telefontext{Telefon}
\def\internettext{Internet}
\def\kontakttext{Kontakt}
\def\banktext{Bankverbindung}
\def\ihrzeichentext{\footnotesize\textsc{Ihr Zeichen}}
\def\ihrschreibentext{\footnotesize\textsc{Ihr Schreiben vom}}
\def\meinzeichentext{\footnotesize\textsc{Mein Zeichen}}
\def\unserzeichentext{\footnotesize\textsc{Unser Zeichen}}
\def\datumtext{\footnotesize\textsc{Datum}}
\def\datum{\number\day.~\ifcase\month\or Januar\or Februar\or
  M\"arz\or April\or Mai\or Juni\or Juli\or August\or September\or
  Oktober\or November\or Dezember\fi \space\number\year}

\DeclareOption{10pt}{\def\@schrift{0}}
\DeclareOption{11pt}{\def\@schrift{1}}
\DeclareOption{12pt}{\def\@schrift{2}}

\let\@docencoding\@empty
\DeclareOption{ansinew}{\def\@docencoding{ansinew}}
\DeclareOption{applemac}{\def\@docencoding{applemac}}
\DeclareOption{ascii}{\def\@docencoding{ascii}}
\DeclareOption{cp1250}{\def\@docencoding{cp1250}}
\DeclareOption{cp1252}{\def\@docencoding{cp1252}}
\DeclareOption{cp437de}{\def\@docencoding{cp437de}}
\DeclareOption{cp437}{\def\@docencoding{cp437}}
\DeclareOption{cp850}{\def\@docencoding{cp850}}
\DeclareOption{cp852}{\def\@docencoding{cp852}}
\DeclareOption{cp865}{\def\@docencoding{cp865}}
\DeclareOption{decmulti}{\def\@docencoding{decmulti}}
\DeclareOption{latin1}{\def\@docencoding{latin1}}
\DeclareOption{latin2}{\def\@docencoding{latin2}}
\DeclareOption{latin3}{\def\@docencoding{latin3}}
\DeclareOption{latin4}{\def\@docencoding{latin4}}
\DeclareOption{latin5}{\def\@docencoding{latin5}}
\DeclareOption{latin9}{\def\@docencoding{latin9}}
\DeclareOption{next}{\def\@docencoding{next}}

\DeclareOption{german}{
  \def\sprache{german}
  \def\adresstext{Adresse}
  \def\telefontext{Telefon}
  \def\internettext{Internet}
  \def\kontakttext{Kontakt}
  \def\banktext{Bankverbindung}
  \def\ihrzeichentext{\footnotesize\textsc{Ihr Zeichen}}
  \def\ihrschreibentext{\footnotesize\textsc{Ihr Schreiben vom}}
  \def\meinzeichentext{\footnotesize\textsc{Mein Zeichen}}
  \def\unserzeichentext{\footnotesize\textsc{Unser Zeichen}}
  \def\datumtext{\footnotesize\textsc{Datum}}
  \def\datum{\number\day.~\ifcase\month\or Januar\or Februar\or
    M\"arz\or April\or Mai\or Juni\or Juli\or August\or September\or
    Oktober\or November\or Dezember\fi \space\number\year}}

\DeclareOption{ngerman}{
  \def\sprache{ngerman}
  \def\adresstext{Adresse}
  \def\telefontext{Telefon}
  \def\internettext{Internet}
  \def\kontakttext{Kontakt}
  \def\banktext{Bankverbindung}
  \def\ihrzeichentext{\footnotesize\textsc{Ihr Zeichen}}
  \def\ihrschreibentext{\footnotesize\textsc{Ihr Schreiben vom}}
  \def\meinzeichentext{\footnotesize\textsc{Mein Zeichen}}
  \def\unserzeichentext{\footnotesize\textsc{Unser Zeichen}}
  \def\datumtext{\footnotesize\textsc{Datum}}
  \def\datum{\number\day.~\ifcase\month\or Januar\or Februar\or
    M\"arz\or April\or Mai\or Juni\or Juli\or August\or September\or
    Oktober\or November\or Dezember\fi \space\number\year}}

\DeclareOption{english}{
  \def\sprache{english}
  \def\adresstext{Address}
  \def\telefontext{Phone}
  \def\internettext{Internet}
  \def\kontakttext{Contact}
  \def\banktext{Bank}
  \def\ihrzeichentext{\footnotesize\textsc{Your Ref.}}
  \def\ihrschreibentext{\footnotesize\textsc{Your Mail}}
  \def\meinzeichentext{\footnotesize\textsc{My Ref.}}
  \def\unserzeichentext{\footnotesize\textsc{Our Ref.}}
  \def\datumtext{\footnotesize\textsc{Date}}}

\DeclareOption{american}{
  \def\sprache{american}
  \def\adresstext{Address}
  \def\telefontext{Phone}
  \def\internettext{Internet}
  \def\kontakttext{Contact}
  \def\banktext{Bank}
  \def\ihrzeichentext{\footnotesize\textsc{Your Ref.}}
  \def\ihrschreibentext{\footnotesize\textsc{Your Mail}}
  \def\meinzeichentext{\footnotesize\textsc{My Ref.}}
  \def\unserzeichentext{\footnotesize\textsc{Our Ref.}}
  \def\datumtext{\footnotesize\textsc{Date}}}

\ExecuteOptions{11pt,@sprache} \ProcessOptions
\LoadClass[1\@schrift pt, a4paper, oneside, final]{letter}[1999/04/29]
\normalsize

\setlength\oddsidemargin{0\p@}
\setlength\evensidemargin{\oddsidemargin}
\setlength\marginparwidth{90\p@}
\setlength\marginparsep{11\p@}
\setlength\marginparpush{5\p@}
\setlength\topmargin{-12.69mm}
\setlength\headheight{4.23mm}
\setlength\headsep{6.35mm}
\setlength\topskip{3.38mm}
\addtolength\footskip{10mm}
\setlength\textheight{168.88mm}
\setlength\textwidth{165mm}

\setlength\lineskip{1\p@}
\setlength\normallineskip{1\p@}

\renewcommand\baselinestretch{1}

\advance\topmargin by \VorschubV
\advance\oddsidemargin by \VorschubH
\setlength\evensidemargin{\oddsidemargin}

\AtEndOfClass{\pagestyle{regularpage}}

\def\Name#1{\def\name{#1}} \def\name{}

\def\RetourAdresse#1{\def\retouradresse{#1}} \def\retouradresse{}
\def\Postvermerk#1{\def\postvermerk{#1}} \def\postvermerk{}
\def\Adresse#1{\def\adresse{#1}} \def\adresse{}

\def\IhrZeichen#1{\def\ihrzeichen{#1}} \def\ihrzeichen{}
\def\IhrSchreiben#1{\def\ihrschreiben{#1}} \def\ihrschreiben{}
\def\MeinZeichen#1{\def\meinzeichen{#1}} \def\meinzeichen{}
\def\Datum#1{\def\datum{#1}} \def\datum{\today}

% IMS: free-form block right of the address window, above the reference
% line (Datum). Absolutely positioned in the header picture - takes no
% space in the flow, empty by default: layout is untouched when unused.
\def\InfoBlock#1{\def\infoblock{#1}} \def\infoblock{}

\def\Betreff#1{\def\betreff{#1}} \def\betreff{}

\def\Anrede#1{\def\anrede{#1}} \def\anrede{}
\def\Gruss#1#2{\def\gruss{#1} \def\grussskip{#2}}
    \def\gruss{} \def\grussskip{}
\def\Unterschrift#1{\def\unterschrift{#1}} \def\unterschrift{}

\def\Anlagen#1{\def\anlagen{#1}} \def\anlagen{}
\def\Verteiler#1{\def\verteiler{#1}} \def\verteiler{}

\def\NameZeileA#1{\def\namezeilea{#1}} \def\namezeilea{}
\def\NameZeileB#1{\def\namezeileb{#1}} \def\namezeileb{}
\def\NameZeileC#1{\def\namezeilec{#1}} \def\namezeilec{}
\def\NameZeileD#1{\def\namezeiled{#1}} \def\namezeiled{}
\def\NameZeileE#1{\def\namezeilee{#1}} \def\namezeilee{}
\def\NameZeileF#1{\def\namezeilef{#1}} \def\namezeilef{}
\def\NameZeileG#1{\def\namezeileg{#1}} \def\namezeileg{}

\def\AdressZeileA#1{\def\adresszeilea{#1}} \def\adresszeilea{}
\def\AdressZeileB#1{\def\adresszeileb{#1}} \def\adresszeileb{}
\def\AdressZeileC#1{\def\adresszeilec{#1}} \def\adresszeilec{}
\def\AdressZeileD#1{\def\adresszeiled{#1}} \def\adresszeiled{}
\def\AdressZeileE#1{\def\adresszeilee{#1}} \def\adresszeilee{}
\def\AdressZeileF#1{\def\adresszeilef{#1}} \def\adresszeilef{}

\def\TelefonZeileA#1{\def\telefonzeilea{#1}} \def\telefonzeilea{}
\def\TelefonZeileB#1{\def\telefonzeileb{#1}} \def\telefonzeileb{}
\def\TelefonZeileC#1{\def\telefonzeilec{#1}} \def\telefonzeilec{}
\def\TelefonZeileD#1{\def\telefonzeiled{#1}} \def\telefonzeiled{}
\def\TelefonZeileE#1{\def\telefonzeilee{#1}} \def\telefonzeilee{}
\def\TelefonZeileF#1{\def\telefonzeilef{#1}} \def\telefonzeilef{}

\def\InternetZeileA#1{\def\internetzeilea{#1}} \def\internetzeilea{}
\def\InternetZeileB#1{\def\internetzeileb{#1}} \def\internetzeileb{}
\def\InternetZeileC#1{\def\internetzeilec{#1}} \def\internetzeilec{}
\def\InternetZeileD#1{\def\internetzeiled{#1}} \def\internetzeiled{}
\def\InternetZeileE#1{\def\internetzeilee{#1}} \def\internetzeilee{}
\def\InternetZeileF#1{\def\internetzeilef{#1}} \def\internetzeilef{}

\def\KontaktZeileA#1{\def\kontaktzeilea{#1}} \def\kontaktzeilea{}
\def\KontaktZeileB#1{\def\kontaktzeileb{#1}} \def\kontaktzeileb{}
\def\KontaktZeileC#1{\def\kontaktzeilec{#1}} \def\kontaktzeilec{}
\def\KontaktZeileD#1{\def\kontaktzeiled{#1}} \def\kontaktzeiled{}
\def\KontaktZeileE#1{\def\kontaktzeilee{#1}} \def\kontaktzeilee{}
\def\KontaktZeileF#1{\def\kontaktzeilef{#1}} \def\kontaktzeilef{}

\def\BankZeileA#1{\def\bankzeilea{#1}} \def\bankzeilea{}
\def\BankZeileB#1{\def\bankzeileb{#1}} \def\bankzeileb{}
\def\BankZeileC#1{\def\bankzeilec{#1}} \def\bankzeilec{}
\def\BankZeileD#1{\def\bankzeiled{#1}} \def\bankzeiled{}
\def\BankZeileE#1{\def\bankzeilee{#1}} \def\bankzeilee{}
\def\BankZeileF#1{\def\bankzeilef{#1}} \def\bankzeilef{}

\newlength{\zeilenlabel@tmp}
\newlength{\zeilenlabel@name}
\newlength{\zeilenlabel@adresse}
\newlength{\zeilenlabel@telefon}
\newlength{\zeilenlabel@internet}
\newlength{\zeilenlabel@kontakt}
\newlength{\zeilenlabel@bank}
\let\zeilenlabel@current\zeilenlabel@name
\def\zeilenlabel@wahl#1{%
  \expandafter\let\expandafter\zeilenlabel@current
    \csname zeilenlabel@#1\endcsname}
\def\ZeilenLabel#1{\makebox[\zeilenlabel@current][l]{#1}}
\def\zeilenlabel@messen#1{%
  \settowidth{\zeilenlabel@tmp}{#1}%
  \ifdim\zeilenlabel@tmp>\zeilenlabel@current
    \global\zeilenlabel@current\zeilenlabel@tmp
  \fi}
\def\zeilenlabel@messeblock#1#2{%
  \zeilenlabel@wahl{#1}%
  \global\zeilenlabel@current\z@
  \setbox\z@\hbox{#2}}


\long\def\Einrueckung#1{\par\begin{tabular}{@{\hspace{1in}}p{5in}@{}}
    #1\end{tabular}\par}

\newif\ifklassisch\klassischfalse
\def\klassisch{\klassischtrue}

\newif\iftrennlinien\trennlinienfalse
\def\trennlinien{\trennlinientrue}
% IMS: repeat the issuer-info footer on EVERY page (default: page 1 only)
\newif\iffussueberall\fussueberallfalse
\def\fussueberall{\fussueberalltrue}

\newif\iflochermarke\lochermarkefalse
\def\lochermarke{\lochermarketrue}

\newif\iffaltmarken\faltmarkenfalse
\def\faltmarken{\faltmarkentrue}

\newif\iffenstermarken\fenstermarkenfalse
\def\fenstermarken{\fenstermarkentrue}

\newif\ifunserzeichen\unserzeichenfalse
\def\unserzeichen{\unserzeichentrue}


\newenvironment{g-brief}{
  \thispagestyle{firstpage}
  \setlength\unitlength{1mm}

  \c@page\@ne
  \interlinepenalty=200
  \clearpage

  \ifx \ihrzeichen\empty \ifx \ihrschreiben\empty \ifx
  \meinzeichen\empty \makebox[45.5mm][l]{} \makebox[55.0mm][l]{}
  \makebox[20.0mm][l]{} \else \makebox[45.5mm][l]{\ihrzeichentext}
  \makebox[55.0mm][l]{\ihrschreibentext} \ifunserzeichen
  \makebox[20.0mm][l]{\unserzeichentext} \else
  \makebox[20.0mm][l]{\meinzeichentext} \fi \fi \else
  \makebox[45.5mm][l]{\ihrzeichentext}
  \makebox[55.0mm][l]{\ihrschreibentext} \ifunserzeichen
  \makebox[20.0mm][l]{\unserzeichentext} \else
  \makebox[20.0mm][l]{\meinzeichentext} \fi \fi \else
  \makebox[45.5mm][l]{\ihrzeichentext}
  \makebox[55.0mm][l]{\ihrschreibentext} \ifunserzeichen
  \makebox[20.0mm][l]{\unserzeichentext} \else
  \makebox[20.0mm][l]{\meinzeichentext} \fi \fi
  \makebox[41.0mm][r]{\datumtext} \\
  \makebox[45.5mm][l]{\ihrzeichen}
  \makebox[55.0mm][l]{\ihrschreiben}
  \makebox[20.0mm][l]{\meinzeichen}
  \makebox[41.0mm][r]{\datum} \par

  \vspace{8mm}

  \ifcase\@ptsize\vspace{0.045pt}\or \vspace{-1.555pt}\or
  \vspace{-2.955pt} \fi

  \ifx \betreff\empty \else \textbf{\betreff} \mbox{} \par \vspace{-1\parskip}
    \vspace{8mm} \fi

  \ifcase\@ptsize\vspace{0.045pt}\or \vspace{-1.555pt}\or
  \vspace{-2.955pt} \fi

  \ifx \anrede\empty \else \anrede \par \fi\nobreak
  \addtolength\textheight{63mm}
  % IMS: with \fussueberall the first-page foot sits 13.4mm lower, so
  % grant the freed space to the page-1 body (later pages use the
  % regular geometry and need nothing)
  \iffussueberall\enlargethispage{13.4mm}\fi}
  { \renewcommand{\baselinestretch}{1.0}
  \ifcase \@ptsize\relax \normalsize \or \small \or \footnotesize \fi

  \vspace{\grussskip} \par \nobreak \stopbreaks \noindent
  \parbox[t]{3.5in}{\raggedright \ignorespaces {\normalsize \ifx
      \gruss\empty \else \gruss \mbox{} \\[16.92mm] \fi \ifx
      \unterschrift\empty \relax \else \unterschrift
    \fi} \strut} \ifx \anlagen\empty \else \vspace{4mm} \par \anlagen
  \par \fi \ifx \verteiler\empty \else \ifx \anlagen\empty
  \vspace{4mm}\par \fi \verteiler \fi}

\def\ps@firstpage{
  \renewcommand{\baselinestretch}{1.0}
  \ifcase \@ptsize\relax
    \normalsize \or \small \or \footnotesize
  \fi
  \headheight16pt\headsep63mm
  \def\@oddhead{
    \unitlength1mm
    \begin{picture}(0,0)
      \put(-6, 3){\parbox{180mm}{\Large \textsc{\quad\name}}}
      \put(-6, 4){\parbox{180mm}{\hfill \normalsize \ifklassisch \textsl{
            \begin{tabular}{r}
	      \namezeilea \quad \\
	      \namezeileb \quad \\
            \end{tabular}} \else \textsc{
            \begin{tabular}{r}
	      \namezeilea \quad \\
	      \namezeileb \quad \\
	    \end{tabular}} \fi}}
      %\iftrennlinien \put(0,-8){\rule{165mm}{0.5pt}} \fi
      \iftrennlinien \put(-9,-7){\rule{180mm}{0.5pt}} \fi
      \iflochermarke \put(-20,- 130.50){\line(1,0){4}} \fi
      \iffaltmarken \put(-15,- 75.16){\line(1,0){3}}
        \put(-15,-182.16){\line(1,0){3}} \fi
      \put( -9, -22.00){\makebox(85,4)
      {\scriptsize \textrm{\retouradresse}}}
      \iftrennlinien \put( -9, -22.10){\line(1,0){85}} \fi
      \put(-1,-28.15){\parbox[t]{3in}{\ifx \postvermerk\empty \hfill \par
        \else \textbf{\postvermerk} \par \vspace{2mm} \fi \adresse}}
      % IMS: InfoBlock, right of the 76mm address window. y offset tuned
      % so the first line aligns with the recipient's NAME (assumes no
      % Postvermerk - the IMS template never sets one); the right edge
      % matches the Datum column. Keep content under ~30mm height.
      \ifx \infoblock\empty \else
        \put(85,-32.05){\parbox[t]{78.7mm}{\raggedleft \infoblock}}
      \fi
      \iffenstermarken
        \put(-9,-18.15){\line( 1, 0){1}} \put(-9,-18.15){\line( 0,-1){1}}
        \put(76,-18.15){\line(-1, 0){1}} \put(76,-18.15){\line( 0,-1){1}}
        \put(-9,-61.00){\line( 1, 0){1}} \put(-9,-61.00){\line( 0, 1){1}}
        \put(76,-61.00){\line(-1, 0){1}} \put(76,-61.00){\line( 0, 1){1}}
        \fi
    \end{picture}
    \hfill
  }
  % IMS: footer body extracted so regularpage can reuse it
  \gdef\gbrieffussinhalt{
    \unitlength1mm
    \begin{picture}(0,0)
      \put(-9,0){\parbox{180mm}{
        \ifx\c@blockzahl\undefined\newcounter{blockzahl}\else\setcounter{blockzahl}{0}\fi
        \tiny \def\@blockbreite{170mm}
        \iftrennlinien \rule{180mm}{0.5pt} \fi
        \ifthenelse{
          \equal{\namezeilea}{\empty} \and \equal{\namezeileb}{\empty} \and
          \equal{\namezeilec}{\empty} \and \equal{\namezeiled}{\empty} \and
          \equal{\namezeilee}{\empty} \and \equal{\namezeilef}{\empty} \and
          \equal{\namezeileg}{\empty}}
          {}{\stepcounter{blockzahl}}
        \ifthenelse{
          \equal{\adresszeilea}{\empty} \and \equal{\adresszeileb}{\empty} \and
          \equal{\adresszeilec}{\empty} \and \equal{\adresszeiled}{\empty} \and
          \equal{\adresszeilee}{\empty} \and \equal{\adresszeilef}{\empty}}
          {}{\stepcounter{blockzahl}}
        \ifthenelse{
          \equal{\kontaktzeilea}{\empty} \and \equal{\kontaktzeileb}{\empty} \and
	  \equal{\kontaktzeilec}{\empty} \and \equal{\kontaktzeiled}{\empty} \and
	  \equal{\kontaktzeilee}{\empty} \and \equal{\kontaktzeilef}{\empty}}
          {}{\stepcounter{blockzahl}}
        \ifthenelse{
          \equal{\bankzeilea}{\empty} \and \equal{\bankzeileb}{\empty} \and
          \equal{\bankzeilec}{\empty} \and \equal{\bankzeiled}{\empty} \and
          \equal{\bankzeilee}{\empty} \and \equal{\bankzeilef}{\empty}}
          {}{\stepcounter{blockzahl}}
        \ifthenelse{\value{blockzahl} = 1}
          {\scriptsize \def\@blockbreite{177mm}}{}
        \ifthenelse{\value{blockzahl} = 2}
          {\scriptsize \def\@blockbreite{88mm}}{}
        \ifthenelse{\value{blockzahl} = 3}
          {\scriptsize \def\@blockbreite{59mm}}{}
        \ifthenelse{\value{blockzahl} = 4}
          {\scriptsize \def\@blockbreite{44mm}}{}
        \ifthenelse{\value{blockzahl} = 5}
          {\tiny \def\@blockbreite{35mm}}{}
        \begingroup
          \let\ZeilenLabel\zeilenlabel@messen
          \zeilenlabel@messeblock{name}{%
            \namezeilea\namezeileb\namezeilec\namezeiled
            \namezeilee\namezeilef\namezeileg}%
          \zeilenlabel@messeblock{adresse}{%
            \adresszeilea\adresszeileb\adresszeilec
            \adresszeiled\adresszeilee\adresszeilef}%
          \zeilenlabel@messeblock{telefon}{%
            \telefonzeilea\telefonzeileb\telefonzeilec
            \telefonzeiled\telefonzeilee\telefonzeilef}%
          \zeilenlabel@messeblock{internet}{%
            \internetzeilea\internetzeileb\internetzeilec
            \internetzeiled\internetzeilee\internetzeilef}%
          \zeilenlabel@messeblock{kontakt}{%
            \kontaktzeilea\kontaktzeileb\kontaktzeilec
            \kontaktzeiled\kontaktzeilee\kontaktzeilef}%
          \zeilenlabel@messeblock{bank}{%
            \bankzeilea\bankzeileb\bankzeilec
            \bankzeiled\bankzeilee\bankzeilef}%
        \endgroup
        \ifthenelse{
          \equal{\namezeilea}{\empty} \and \equal{\namezeileb}{\empty} \and
          \equal{\namezeilec}{\empty} \and \equal{\namezeiled}{\empty} \and
          \equal{\namezeilee}{\empty} \and \equal{\namezeilef}{\empty} \and
          \equal{\namezeileg}{\empty}}

          {}{\begin{minipage}[t]{\@blockbreite}\zeilenlabel@wahl{name}{\textbf{\textsc{\name}}} \\
            \namezeilea \hspace*{0mm} \\ \namezeileb \hspace*{0mm} \\
            \namezeilec \hspace*{0mm} \\ \namezeiled \hspace*{0mm} \\
            \namezeilee \hspace*{0mm} \\ \namezeilef \hspace*{0mm} \\
            \namezeileg \hspace*{0mm}
          \end{minipage}}
        \ifthenelse{
          \equal{\adresszeilea}{\empty} \and \equal{\adresszeileb}{\empty} \and
          \equal{\adresszeilec}{\empty} \and \equal{\adresszeiled}{\empty} \and
          \equal{\adresszeilee}{\empty} \and \equal{\adresszeilef}{\empty}}
          {}{\begin{minipage}[t]{\@blockbreite}\zeilenlabel@wahl{adresse}{\textbf{\textsc{\adresstext}}} \\~\\
            \adresszeilea \hspace*{0mm} \\ \adresszeileb \hspace*{0mm} \\
            \adresszeilec \hspace*{0mm} \\ \adresszeiled \hspace*{0mm} \\
            \adresszeilee \hspace*{0mm} \\ \adresszeilef \hspace*{0mm}
          \end{minipage}}
        \ifthenelse{
          \equal{\kontaktzeilea}{\empty} \and \equal{\kontaktzeileb}{\empty} \and
	  \equal{\kontaktzeilec}{\empty} \and \equal{\kontaktzeiled}{\empty} \and
          \equal{\kontaktzeilee}{\empty} \and \equal{\kontaktzeilef}{\empty}}
          {}{\begin{minipage}[t]{\@blockbreite}\zeilenlabel@wahl{kontakt}{\textbf{\textsc{\kontakttext}}} \\~\\
            \kontaktzeilea\hspace*{0mm} \\ \kontaktzeileb\hspace*{0mm} \\
            \kontaktzeilec\hspace*{0mm} \\ \kontaktzeiled\hspace*{0mm} \\
            \kontaktzeilee\hspace*{0mm} \\ \kontaktzeilef\hspace*{0mm}
          \end{minipage}}
        \ifthenelse{
          \equal{\bankzeilea}{\empty} \and \equal{\bankzeileb}{\empty} \and
          \equal{\bankzeilec}{\empty} \and \equal{\bankzeiled}{\empty} \and
          \equal{\bankzeilee}{\empty} \and \equal{\bankzeilef}{\empty}}
          {}{\begin{minipage}[t]{\@blockbreite}\zeilenlabel@wahl{bank}{\textbf{\textsc{\banktext}}} \\~\\
            \bankzeilea\hspace*{0mm} \\ \bankzeileb\hspace*{0mm} \\
            \bankzeilec\hspace*{0mm} \\ \bankzeiled\hspace*{0mm} \\
            \bankzeilee\hspace*{0mm} \\ \bankzeilef\hspace*{0mm}
          \end{minipage}}}}
    \end{picture} \hfill}
  % IMS: with \fussueberall the first-page foot shifts 13.4mm down to
  % the regular-page anchor - the class's original first-page geometry
  % (headsep/textheight interplay) parks it higher, which only shows
  % once later pages have a footer to compare against
  \def\@oddfoot{\iffussueberall
      \unitlength1mm\begin{picture}(0,0)\put(0,-13.4){\gbrieffussinhalt}\end{picture}\hfill
    \else \gbrieffussinhalt \fi}
  \def\@evenhead{\@oddhead} \def\@evenfoot{\@oddfoot}}

\def\ps@regularpage{ \headheight36pt\def\@oddhead{\unitlength1mm
    \begin{picture}(0,0)
      \put(-6,3){\makebox(171,15){\normalsize
        \textsc{{\Large\quad}\name\hfill\pagename\ \thepage\quad\hfill
        \datum}}}
      \iftrennlinien \put(0,0){\rule{165mm}{0.5pt}} \fi
    \end{picture}\hfill}
  % IMS: with \fussueberall the info footer appears on every page
  \def\@oddfoot{\iffussueberall \gbrieffussinhalt \else \empty \fi}
  \def\@evenhead{\@oddhead}
  \def\@evenfoot{\@oddfoot}}


\IfFileExists{babel.sty}
  {% IMS: provide=* lets babel fall back to its bundled locale ini files
% (minimal TeX Live installs lack the legacy ngerman.ldf)
\RequirePackage[\sprache, provide=*]{babel}[2001/03/01]}
  {\ClassError{g-brief}
    {Babel not installed !!!}
    {Get babel package !!!}}

\ifx \@docencoding\empty \else
\IfFileExists{inputenc.sty}
  {\RequirePackage[\@docencoding]{inputenc}}
  {\ClassError{g-brief}
    {LaTeX2e not complete installed or out of date !!!}
    {Get current LaTeX2e !!!}}
\fi

\IfFileExists{marvosym.sty}
  {\RequirePackage{marvosym}}
  {}{}
\IfFileExists{europs.sty}
  {\RequirePackage{europs}}
  {}{}
\IfFileExists{eurosym.sty}
  {\RequirePackage{eurosym}}
  {}{}


\endinput
%%
%% End of file `g-brief2.cls'.
