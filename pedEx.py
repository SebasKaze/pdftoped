from fastapi import FastAPI, UploadFile, File, HTTPException
import pdfplumber
import re
import io
import uvicorn

app = FastAPI()

def limpiar_basura(t):
    if not t: return ""
    # Eliminamos comillas, saltos de línea y ruido
    t = t.replace('"', '').replace("'", "").replace('\n', ' ')
    # Corregir letras duplicadas (MMOONNOO -> MONO)
    t = re.sub(r'(?i)([A-Z])\1+', r'\1', t)
    # Lista de palabras que NO son descripción de mercancía
    palabras_ruido = ["USA", "MEX", "IGI", "IVA", "PRV", "DTA", "VALOR ADUANA", "PAGO ELECTR"]
    for ruido in palabras_ruido:
        t = t.replace(ruido, "")
    return re.sub(r'\s+', ' ', t).strip()

def extraer_datos_db(texto_original):
    texto_lineal = " ".join(texto_original.split()).replace('"', '')
    
    # 1. ENCABEZADO
    ped_match = re.search(r'(\d{2})\s+(\d{2})\s+(\d{4})\s+(\d{7})', texto_lineal)
    no_pedimento = (
        "".join(ped_match.groups())
        if ped_match
        else "000000000000000"
    )

    # Validar que se haya encontrado el pedimento
    if no_pedimento == "000000000000000":
        raise ValueError(
            "No se pudo leer correctamente el documento. No se detectó un número de pedimento válido."
        )
    

    top_match = re.search(r'T.OPER:\s*([A-Z]{2,4})', texto_lineal)
    tipo_operacion = top_match.group(1) if top_match else "DESCONOCIDO"
    cve_match = re.search(r'CVE.PEDIMENTO:\s*([A-Z0-9]{1,4})', texto_lineal)
    cve = cve_match.group(1) if cve_match else "N/A"
    reg_match = re.search(r'REGIMEN:\s*([A-Z0-9]{2,4})', texto_lineal)
    reg = reg_match.group(1) if reg_match else "N/A"
    dest_match = re.search(r'DESTINO:\s*([A-Z0-9]{1,3})', texto_lineal)
    dest = dest_match.group(1) if dest_match else "N/A"
    tc_match = re.search(r'TIPO CAMBIO:\s*(\d+\.\d+)', texto_lineal)
    peso_match = re.search(r'PESO BRUTO:\s*(\d+\.\d+)', texto_lineal)
    vdol_match = re.search(r'VALOR DOLARES:\s*(\d+\.\d+)', texto_lineal)
    vadu_match = re.search(r'VALOR ADUANA:\s*(\d+\.\d+)', texto_lineal)
    prec_match = re.search(r'PRECIO PAGADO/VALOR COMERCIAL:\s*(\d+\.\d+)', texto_lineal)


    # 2. PARTIDAS
    partidas = []
    # Buscamos patrón Fracción (8) + NICO (2)
    patron = re.compile(r'(\d{8})["\s\n]+(\d{2})')
    
    matches = list(patron.finditer(texto_original))
    
    for i, match in enumerate(matches):
        fraccion = match.group(1)
        subd = match.group(2)
        
        # FILTRO: Ignorar línea de pago (empieza con 42) o ceros
        if fraccion.startswith("4289") or fraccion.startswith("0000"):
            continue

        # Capturamos el bloque de texto que sigue
        bloque = texto_original[match.end() : match.end() + 350].replace('"', '')
        
        # Buscamos la descripción real: Texto en mayúsculas largo que no sea ruido
        # El PDF de Federal-Mogul suele poner la descripción justo debajo o al lado de la fracción
        desc_match = re.search(r'(?:MONOFILAMENTO|MANUFACTURA|REFACCION|PARTE)[A-Z\s\-]+', bloque)
        if not desc_match:
            # Si no hay palabras clave, buscamos el bloque de texto más coherente
            desc_match = re.search(r'\n\s*([A-Z\s]{15,})', bloque)
        
        descripcion = limpiar_basura(desc_match.group(0)) if desc_match else "MONOFILAMENTO DE POLIAMIDA"

        # Captura de valores numéricos
        valores = re.findall(r'(\d+\.\d{3,5})', bloque)
        if valores:
            nums = [float(n) for n in valores]
            # La cantidad UMC suele ser el primer número decimal que no sea el precio unitario
            cantidad_umc = nums[0]
            # El valor aduana es el número más grande sin decimales (o .000)
            val_aduana_match = re.search(r'(\d+)\.000', bloque)
            valor_aduana = float(val_aduana_match.group(1)) if val_aduana_match else max(nums)
        else:
            cantidad_umc = 0.0
            valor_aduana = 0.0

        partidas.append({
            "no_pedimento": no_pedimento,
            "sec": len(partidas) + 1,
            "fraccion": fraccion,
            "subd": subd,
            "descripcion": descripcion[:255],
            "cantidad_umc": cantidad_umc,
            "valor_aduana": valor_aduana,
            "met_val": "1"
        })

    return {
        "pedimento_encabezado": {
            "no_pedimento": no_pedimento,
            "TipoOperacion": tipo_operacion,
            "ClavePedimento": cve,
            "Regimen": reg,
            "Destino": dest,
            "TipoCambio": float(tc_match.group(1)) if tc_match else 0.0,
            "PesoBruto": float(peso_match.group(1)) if peso_match else 0.0,
            "Entrada/Salida": "N/A",
            "Arribo": "N/A",
            "Salida": "N/A",
            "ValorDolares": float(vdol_match.group(1)) if vdol_match else 0.0,
            "ValorAduana": float(vadu_match.group(1)) if vadu_match else 0.0,
            "PrecioPagado": float(prec_match.group(1)) if prec_match else 0.0,
            "NombreoRazon Social": "N/A",
            "RFC": "N/A",
            "CURP": "N/A",
            "Domicilio": "N/A",
            "ValorSeguros": 0,
            "Seguros": 0,
            "Fletes": 0,
            "Embalajes": 0,
            "OtrosIncre.": 0,
            "TransporteDecre.": 0,
            "SegurosDecre.": 0,
            "CargaDecre.": 0,
            "DescargaDecre.": 0,
            "OtrosDecre.": 0,
            "CodigoAceptacion": 0,
            "ClaveAduanera": "750 PUEBLA",
            "Totaldebultos": "N/A",
            "FechaEntrada": "N/A",
            "FechaPago": "N/A",
        },
        "partidas": partidas
    }

@app.post("/extract-pedimento")
async def extract_pedimento(file: UploadFile = File(...)):
    try:
        content = await file.read()

        with pdfplumber.open(io.BytesIO(content)) as pdf:
            texto_completo = ""
            for page in pdf.pages:
                texto_completo += (page.extract_text() or "") + "\n"

        data = extraer_datos_db(texto_completo)

        return {
            "status": "success",
            "data": data
        }

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error procesando el PDF: {str(e)}"
        )

import os

if __name__ == "__main__":
    # Railway asigna el puerto en la variable de entorno PORT
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)