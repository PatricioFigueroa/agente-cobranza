import re
import unicodedata

URL = r"https?://[^\s<>\[\]()]+"
# Dominios escritos sin esquema, como "www.pagos.cl/x" o "pagos-chile.cl". No toca correos.
DOMINIO = r"(?<![\w@./-])(?:[a-z0-9-]{2,}\.)+[a-z]{2,}(?:/[^\s<>\[\]()]*)?"
CIFRA_ENTERA = r"(?:\d{1,3}(?:\.\d{3})+|\d+)"
CIFRA_EXPLICITA = r"\d+(?:[.,]\d+)*"
MESES = r"(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)"
ESTRUCTURAS = (
    rf"{MESES}\s+(?:de(?:l)?\s+)?\d{{4}}"
    r"|\d{4}-\d{2}-\d{2}"
    r"|(?:0?[1-9]|[12]\d|3[01])(?P<sep>[./-])(?:0?[1-9]|1[0-2])(?:(?P=sep)\d{4})?(?!\d|[./-]\d)"
    r"|\d{1,2}:\d{2}(?::\d{2})?"
    r"|(?:\d{1,2}(?:\.\d{3}){2}|\d{7,8})-[0-9k]"
    r"|\d{1,2}\.\d{3}\.\*{3}-\*"
    r"|(?:\+56[\s-]*|\b(?:tel[eé]fono|fono|celular)\s*:?\s*(?:\+?56[\s-]*)?)(?:\d[\s-]*){8}\d"
    r"|[29][ -]\d{4}[ -]\d{4}"
)
NUMEROS = re.compile(
    rf"{URL}"
    # "15 mil", "1,5 millones", "200 lucas" o "15k" no se pueden contrastar con la base: se rechazan.
    rf"|(?<![\w.])(?P<magnitud>\$?\s*{CIFRA_EXPLICITA}\s*(?:mil|mill[oó]n(?:es)?|lucas?|palos?|mm|k)\b)"
    rf"|(?<![\w.])(?P<moneda>-?\s*\$\s*-?{CIFRA_EXPLICITA}|-?CLP\s+{CIFRA_EXPLICITA}"
    rf"|-?{CIFRA_EXPLICITA}\s*(?:pesos|CLP)\b)"
    rf"|(?<![\w.])(?:{ESTRUCTURAS})(?!\w)"
    rf"|(?<![\w.])(?P<numero>-?{CIFRA_ENTERA})(?!\w|\.\d)",
    re.IGNORECASE,
)
FRASES_PROHIBIDAS = re.compile(
    r"\b(?:embargos?|embargar(?:emos)?|demandas?|demandar(?:emos)?|juicios?|tribunal(?:es)?|"
    r"judicial(?:es|mente)?|d\s*i\s*c\s*o\s*m|carcel(?:es)?|detencion(?:es)?|"
    r"(?:acciones?|medidas?|consecuencias?) legal(?:es)?|abogad[oa]s?|sancion(?:es)?|remates?|"
    r"boletin comercial|registro de morosos|equifax|retencion(?:es)?|retener|retendremos|"
    r"empleador(?:es)?|su jefe|familiares|vecinos)\b"
)


def normalizar(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def leer_montos(texto: str, *, incluir_cifras_breves: bool = False) -> tuple[set[int], bool]:
    montos = set()
    formato_invalido = False
    for coincidencia in NUMEROS.finditer(unicodedata.normalize("NFKC", texto)):
        if coincidencia["magnitud"]:
            formato_invalido = True
            continue
        moneda = coincidencia["moneda"]
        numero = moneda or coincidencia["numero"]
        if numero is not None:
            cifra = re.search(CIFRA_EXPLICITA, numero).group()
            if moneda is None and not incluir_cifras_breves and len(cifra) < 4:
                continue
            if not re.fullmatch(CIFRA_ENTERA, cifra):
                formato_invalido = True
                continue
            monto = int(cifra.replace(".", ""))
            montos.add(-monto if "-" in numero else monto)
    return montos, formato_invalido


def extraer_montos(texto: str) -> set[int]:
    montos, _ = leer_montos(texto)
    return montos


def contiene_frase_prohibida(texto: str) -> bool:
    palabras = re.sub(r"[\W_]+", " ", normalizar(texto))
    return FRASES_PROHIBIDAS.search(palabras) is not None


def detectar_bloqueo(
    texto: str, montos_permitidos: set[int], enlaces_permitidos: set[str] | None = None,
) -> str | None:
    if contiene_frase_prohibida(texto):
        return "La respuesta contenía lenguaje prohibido."
    montos, formato_invalido = leer_montos(texto)
    if formato_invalido or not montos <= montos_permitidos:
        return "La respuesta contenía un monto no verificado."
    enlaces = {enlace.rstrip(".,;:!?") for enlace in re.findall(URL, texto, re.IGNORECASE)}
    sin_urls = re.sub(URL, " ", texto, flags=re.IGNORECASE)
    if not enlaces <= (enlaces_permitidos or set()) or re.search(DOMINIO, sin_urls, re.IGNORECASE):
        return "La respuesta contenía un enlace no verificado."
    return None
