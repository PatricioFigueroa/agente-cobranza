interface BloqueoGestion {
  codigo: string
  motivo: string
}

export class ErrorApi extends Error {
  readonly estado: number
  readonly bloqueo: BloqueoGestion | undefined

  constructor(estado: number, bloqueo?: BloqueoGestion) {
    super(bloqueo?.motivo ?? 'La API respondió con un error.')
    this.estado = estado
    this.bloqueo = bloqueo
  }
}
