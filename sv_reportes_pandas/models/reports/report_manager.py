# models/reports/report_manager.py

class ReportManager:
    """Manages report registration and execution."""
    
    _instance = None
    _reports = {}
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ReportManager, cls).__new__(cls)
            # Initialize reports here
            from . import anexo1_dte
            from . import anexo2_dte
            from . import anexo3_dte
            from . import anexo7_dte
            from . import anexo5_dte
            from . import anexo8_dte
            from . import balance_general
            from . import balance_resultados
            from . import anexo_estados_financieros
            from . import libro_ventas_consumidor
            from . import libro_ventas_contribuyentes_dte
            from . import balance_comprobacion
            from . import libro_compras
            from . import libro_diario
            from . import libro_mayor
            from . import anexos_balance
            from . import libro_diario_general
            from . import consulta_cuenta
            from . import mayor_auxiliar
            from . import libro_auxiliar
            from . import ad_valorem
            from . import f960_donacion
            from . import anexo6_dte
            from . import anexo_f14
            from . import anexo2_dte_ventas
            from . import resumen_compras
            from . import reporte_retencion
            
            #cls._instance.register_report(anexo1_dte.SalesReport)
            cls._instance.register_report(anexo1_dte.Anexo1DTE)
            cls._instance.register_report(anexo2_dte.Anexo2DTE)
            cls._instance.register_report(anexo3_dte.Anexo3DTE)
            cls._instance.register_report(anexo5_dte.Anexo5DTE)
            cls._instance.register_report(anexo6_dte.Anexo6DTE)
            cls._instance.register_report(anexo7_dte.Anexo7DTE)
            cls._instance.register_report(anexo8_dte.Anexo8DTE)
            cls._instance.register_report(anexo2_dte_ventas.VentasConsumidorFinal)
            cls._instance.register_report(f960_donacion.f960donacion)
            cls._instance.register_report(anexo_f14.AnexoF14)
            cls._instance.register_report(balance_general.BalanceGeneral)
            cls._instance.register_report(balance_resultados.BalanceResultados)
            cls._instance.register_report(anexo_estados_financieros.AnexosEstadosFinancieros)
            cls._instance.register_report(libro_ventas_consumidor.LibroVentasConsumidor)
            cls._instance.register_report(libro_ventas_contribuyentes_dte.LibroVentasContribuyente)
            cls._instance.register_report(balance_comprobacion.BalanceComprobacion)
            cls._instance.register_report(libro_diario.LibroGeneral)
            cls._instance.register_report(libro_mayor.LibroMayor)
            cls._instance.register_report(anexos_balance.AnexosBalance)
            cls._instance.register_report(libro_compras.LibroCompras)
            cls._instance.register_report(libro_diario_general.LibroDiarioGeneral)
            cls._instance.register_report(consulta_cuenta.ConsultaCuenta)
            cls._instance.register_report(mayor_auxiliar.MayorAuxiliar)
            cls._instance.register_report(libro_auxiliar.LibroAuxiliar)
            cls._instance.register_report(ad_valorem.AdValoremReport)
            cls._instance.register_report(resumen_compras.ResumenCompras)
            cls._instance.register_report(reporte_retencion.ReporteRetencion)


        return cls._instance
    
    def __init__(self):
        self.env = None
    
    def set_env(self, env):
        """Sets the environment for report execution."""
        self.env = env
        
    def register_report(self, report_class):
        """Registers a new report class."""
        self._reports[report_class.report_name] = report_class
        
    def get_report(self, report_name):
        """Gets a report instance by name."""
        if not self.env:
            raise ValueError("Environment not set. Call set_env first.")
            
        report_class = self._reports.get(report_name)
        if not report_class:
            raise ValueError(f"Report {report_name} not found")
        return report_class(self.env)
        
    def get_available_reports(self):
        """Gets list of available reports with their parameters."""
        if not self.env:
            return {}
            
        return {
            name: report(self.env).parameters 
            for name, report in self._reports.items()
        }