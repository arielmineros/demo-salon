{
    'name': 'El Salvador - Control de asistencia',
    'version': '18.0.1.0.0',
    'category': 'Human Resources/Attendances',
    'summary': 'Horarios rotativos, llegadas tarde, faltas y horas extra con cierre de quincena para la planilla',
    'description': """
Control de asistencia (Biggest)
===============================

Horarios
--------
* Turnos: son los Horarios de trabajo de Odoo (Asistencias > Horarios > Turnos).
* Programación: una fila por empleado y período (desde / hasta / turno) que en esas fechas
  reemplaza al horario del contrato. Quien no tiene filas usa el de su contrato.
* Asistente "Programar horarios": a varios empleados (o a un departamento) les pone un turno o
  una rotación (Turno A, Turno B... que cambia cada N semanas). Lo que ya estaba programado en
  ese rango se reemplaza.

Cálculo diario (con las marcaciones y el turno de cada día)
-----------------------------------------------------------
* Llegada tarde: tiempo del turno entre la hora de entrada y la primera marcación, en minutos
  enteros (8:05:40 cuenta como 8:05). Sin almuerzo, asuetos ni ausencias aprobadas.
* Falta: día del turno ya terminado, sin ninguna marcación, sin asueto y sin ausencia
  aprobada. Solo desde la primera marcación del empleado (quien nunca ha marcado no tiene
  faltas).
* Horas extra: tiempo marcado después de la salida del turno (llegar temprano no cuenta), desde
  30 minutos en el día (parámetro "sv_overtime_min_minutes"). En un día sin turno todo lo
  trabajado (sin el almuerzo) es hora extra; en asueto son horas asueto. Una salida puesta sola a las
  23:59:59 (no marcó la salida) no cuenta. Se proponen y RR. HH. las aprueba o rechaza.
* Normales y nocturnas: cada hora extra se divide en normales y nocturnas (franja nocturna, ver
  abajo; solo para empleados con "Aplicar horas nocturnas", a los demás todo es normal). Al aprobar,
  RR. HH. indica cuántas normales y cuántas nocturnas se pagan.

Horas nocturnas
---------------
* Franja nocturna: de 19:00 a 06:00 (Código de Trabajo, art. 161), parámetro "sv_night_hours".
* Solo para empleados con "Aplicar horas nocturnas". Dentro del turno son automáticas, sin
  aprobación: lo marcado dentro de la jornada del turno que cae en la franja (no en asuetos, donde
  todo es hora asueto). A eso se suma la parte nocturna de las horas extra aprobadas.
* Van a la entrada "Horas nocturnas" de la nómina (recargo del 25 %).

Justificar (con Ausencias)
--------------------------
* Llegadas tarde y faltas tienen estado "Sin justificar" (rojo) o "Justificada" (verde).
* Justificar = registrar un permiso aprobado en Ausencias (tipo, motivo y documento de respaldo):
  por horas para una llegada tarde (desde la entrada del turno hasta la marcación) o por el día
  para una falta. Un permiso registrado directamente en Ausencias también justifica, y si se
  rechaza vuelve a "Sin justificar". Con goce no se descuenta; sin goce se descuenta como
  permiso sin goce.
* Acción de personal (PDF para firmar): llegadas tarde y faltas del empleado en la quincena,
  minutos de gracia y descuento estimado, con el diseño de documentos de la compañía.

Control de asistencia (Asistencias > Control de asistencia)
-----------------------------------------------------------
* Cierres de quincena: Calcular, revisar, imprimir las acciones de personal y Aprobar. Al
  aprobar, las horas extra que nadie aprobó quedan rechazadas y todo queda fijo.
* Por empleado: una tarjeta por persona con llegadas tarde (h/min), días faltados y horas
  extra; al abrirla, sus llegadas tarde, faltas, horas extra y permisos para gestionarlos.
* Listas de llegadas tarde, faltas y horas extra agrupadas por quincena y empleado, para
  justificar o aprobar varias a la vez.
* La nómina (planilla ordinaria) toma solo lo de los cierres aprobados de su período:

  - Llegadas tarde: hasta 20 minutos sin justificar en la quincena no se descuenta nada; desde
    21 se descuentan todos (parámetro "sv_late_grace_minutes"; el doble en un cierre mensual).
    Van a la entrada "Llegadas tarde (minutos)" y se restan del salario básico.
  - Faltas: cada una descuenta un día de salario, como un permiso sin goce.
  - Horas extra y horas asueto aprobadas: entradas "Horas extras" y "Horas asueto"; horas
    nocturnas (del turno y de las extra aprobadas): entrada "Horas nocturnas".

* Si RR. HH. escribe a mano una de esas entradas, se respeta la suya. La nómina avisa si su
  período no tiene un cierre aprobado.
    """,
    'author': 'Edwin Solano',
    'website': 'https://ipcomla.net',
    'depends': ['hr_attendance', 'hr_holidays', 'mail', 'sv_rrhh'],
    'data': [
        'security/ir.model.access.csv',
        'data/sv_rule_parameter_data.xml',
        'data/sv_other_deduction_type_data.xml',
        'data/ir_cron_data.xml',
        'views/sv_employee_schedule_views.xml',
        'views/sv_late_arrival_views.xml',
        'views/sv_night_shift_views.xml',
        'views/sv_other_deduction_views.xml',
        'views/sv_attendance_close_views.xml',
        'views/sv_attendance_card_views.xml',
        'views/hr_payslip_run_views.xml',
        'wizard/sv_schedule_wizard_views.xml',
        'wizard/sv_attendance_wizard_views.xml',
        'report/personnel_action_templates.xml',
        'views/res_config_settings_views.xml',
        'views/sv_asistencia_menus.xml',
    ],
    'installable': True,
    'license': 'OPL-1',
}
