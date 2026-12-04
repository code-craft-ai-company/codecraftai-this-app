"""
.. module:: thisapplication
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module that containing the `ThisApplication` object.

.. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import Any, Optional, Union

import os

from configparser import ConfigParser
from datetime import datetime

from ccai.errors.exceptions import SemanticError

from ccai.xmodules.xdatetime import DATETIME_FORMAT_TIMESTAMP

from ccai.thisapp.appvardesc import AppVarDesc, VariableSource, ValueConverter
from ccai.thisapp.appvarset import AppVarSet
from ccai.thisapp.context import Context

from ccai.thisapp.personavariables import PersonaVariablesDesc


# The separator used to join list values when they are exported to the environment of child
# processes.  It matches the separator used by `ccai.extension` for extension module lists
# (``EXT_MOD_SEP``) so a child process splits the value back into the same items.
ENVIRONMENT_LIST_SEP = ","


class ThisApplication:
    """
        Represents a single point of service for interacting with the application presence.
    """

    def __init__(self, *, name: str, logger_name: str, log_basename: str, presence_dir: str, log_directory: str,
                 settings_file: str, extensions: str, service_name: str, **other):
        """
            Constructs an `ThisApplication` object.

            :param name: A one-word short name for the application.
            :param presence_dir: The directory that will represent the settings, configuration, and data storage
                                 presence for the application.
            :param settings_file: The path to the settings file that stores the application default settings.
            :param extension_modules: A 
        """

        if "from_establish_app_persona" not in other:
            errmsg = "The `ThisApplication` singleton object should not be instantiated directly. Call `establish_app_persona` " \
                     "to establish application wide presence settings and then use the wellknown singleton to access the application presence" \
                     "instance."
            raise SemanticError(errmsg)

        self._name = name
        self._presence_dir = presence_dir
        self._settings_file = os.path.expandvars(os.path.expanduser(settings_file))
        self._extensions = extensions
        self._logger_name = logger_name
        self._log_basename = log_basename
        self._log_directory = log_directory
        self._service_name = service_name


        self._config_parser = ConfigParser()
        if os.path.exists(self._settings_file):
            self._config_parser.read(self._settings_file)

        self._context = Context()

        self._startup_variables = {}
        self._startup_variables.update(os.environ)

        self._resolved_variables = {}

        self._application_variables = {}

        return
    
    @property
    def config_parser(self):
        return self._config_parser

    @property
    def context(self):
        return self._context
    
    @property
    def extensions(self):
        return self._extensions
    
    @property
    def logger_name(self):
        return self._logger_name
    
    @property
    def log_basename(self):
        return self._log_basename
    
    @property
    def log_directory(self):
        return self._log_directory
    
    @property
    def name(self):
        return self._name
    
    @property
    def presence_dir(self):
        return self._presence_dir
    
    @property
    def service_name(self):
        return self._service_name
    
    @property
    def settings_file(self):
        return self._settings_file


    def context_insert(self, path: str, obj: Any):
        """
            Insert an object at the path specified.

            :param path: Path where the object is to be inserted
            :param obj: The object to insert

            :raises: :class:`ValueError`
        """
        self._context.insert(path, obj)
        return


    def context_lookup(self, path: str, default: Optional[Any]=None, raise_error=False) -> Any:
        """
            Lookup an object at the path specified.

            :param path: Path where the desired object is located.
            :param default: Optional default value that should be set and returned
                            if the lookup fails.

            :returns: The object stored at the specified path.

            :raises: :class:`LookupError`
        """
        found_node = self._context.lookup(path, default=default, raise_error=raise_error)
        return found_node

    def forget_variable(self, variable_desc: AppVarDesc):
        """
            Causes the application instance to forget a variable.  This is useful to force the re-resolution of the
            variable meaning, it forces the re-application of the variable search order to resolve the most applicable
            values source (settings, environment, or override)
        
            :param variable_desc: A description of the variable being retrieved.
        """
        vkey = variable_desc.key

        if vkey in self._application_variables:
            del self._application_variables[vkey]

        return

    def get_variable_value(self, variable_desc: AppVarDesc, default: Optional[str]=..., converter: Optional[ValueConverter] = None) -> Union[str, Any]:
        """
            Gets the value of an application variable using the settings order of precedence.  The order of presence is:
              - If the variable value has been overridden at the application level, use the override value
              - If an environment variable is found, use the environment value
              - If a value is specified in the settings file, use the settings value
              - Else use the value passed as the default parameter to this method..

            :param variable_desc: A description of the variable being retrieved.
            :param default: The default value to return if the variable is not found.
            :param converter: A lambda expression of function that will convert the str value to a consumable python type.
                              When no `converter` is passed, the converter declared on the variable description is
                              applied, but only when the raw value is a string (environment, settings file or a string
                              default); override values that are already python objects are returned as-is.

            :returns: A str value or type if a converter was passed or declared, or `None` when an optional variable
                      has no value.

            ..note:: The values being input as the default should be in string format.  The value coming out of this function will be a string unless
                     a `converter` parameter is provided or declared on the variable description.
        """

        vkey = variable_desc.key
        vname = variable_desc.name

        if vkey not in self._application_variables:

            default_found = ...
            if default is not ...:
                default_found = default
            elif variable_desc.default is not ...:
                default_found = variable_desc.default

            sname = variable_desc.section

            vval = ...
            if variable_desc.source & VariableSource.ENVIRONMENT and  vname in os.environ:
                vval = os.environ[vname]
            elif variable_desc.source & VariableSource.SETTINGS and sname in self._config_parser:
                conf_section = self._config_parser[sname]
                if vname in conf_section:
                    vval = conf_section[vname]
                elif default_found is not ...:
                    vval = default_found
            elif default_found is not ...:
                vval = default_found

            if vval is not ...:
                self._application_variables[vkey] = vval
            elif not variable_desc.required:
                vval = None
                self._application_variables[vkey] = vval
            else:
                errmsg = f"The '{sname}->{vname}' setting is required."
                raise KeyError(errmsg)

        else:
            vval = self._application_variables[vkey]

        if converter is not None:
            if vval is not None:
                vval = converter(vval)
        elif variable_desc.converter is not None and isinstance(vval, str):
            vval = variable_desc.converter(vval)

        return vval


    def override_variable_value(self, variable_desc: AppVarDesc, new_value: Any):
        """
            Used to override an application level variable because an input parameter with higher precedence to the settings file
            environment variable was passed.  For example, an input parameter on the commandline that was associated with
            the variable.

            :param variable_desc: TA description of the variable being overridden.
            :param new_value: The new value to assign to the application variable.
        """

        vkey = variable_desc.key
        vname = variable_desc.name
        
        self._application_variables[vkey] = new_value
        
        if variable_desc.source & VariableSource.ENVIRONMENT and variable_desc.overrides:
            envval = self._format_environment_value(new_value)
            os.environ[vname] = envval
        
        # We only support overriding a subset of ThisApplication members in this way as only
        # some variables have a delayed initialization requirement.
        vname = variable_desc.name
        if vname ==  PersonaVariablesDesc.AM_SERVICE_NAME.name:
            self._service_name = new_value
        elif vname == PersonaVariablesDesc.AM_LOG_BASENAME.name:
            self._log_basename = new_value
        elif vname == PersonaVariablesDesc.AM_LOG_DIRECTORY.name:
            self._log_directory = new_value
        elif vname == PersonaVariablesDesc.AM_LOGGER_NAME.name:
            self._logger_name = new_value

        # Mirror _perform_variable_resolution: persist the override into the
        # Context when the variable declares a context_path, so activation paths
        # (e.g. ContextPaths.OUTPUT_DIRECTORY set via override at activation time)
        # are populated by overrides and not just by lazy resolution.
        if variable_desc.context_path is not None:
            self._context.insert(variable_desc.context_path, new_value)

        return


    def resolve_variable_set(self, variable_set: AppVarSet):
        """
            Resolve the variables that are attached to the `AppVarSet` being passed.

            :param variable_set: A variable set that has variables attached that should be resolved.
        """

        variable_items = variable_set.items()

        for vdesc in variable_items:
            vkey = vdesc.key

            # Only resolve variables that haven't already been resolved
            if vkey not in self._resolved_variables:
                self._perform_variable_resolution(vdesc)
                self._resolved_variables[vkey] = True

        return

    def _format_environment_value(self, value: Any) -> str:
        """
            Formats an override value as the text that is exported to the environment, so that a child process
            reading the environment variable can convert it back to the same value.

            :param value: The override value to format.

            :returns: The text to store in the environment variable.  A `datetime` is formatted with
                      `DATETIME_FORMAT_TIMESTAMP` (which `resolve_runtime_variables` parses), a list or tuple is joined
                      with `ENVIRONMENT_LIST_SEP` and any other non-string value is passed through `str`.
        """

        if isinstance(value, str):
            rtnval = value
        elif isinstance(value, datetime):
            rtnval = value.strftime(DATETIME_FORMAT_TIMESTAMP)
        elif isinstance(value, (list, tuple)):
            rtnval = ENVIRONMENT_LIST_SEP.join([str(item) for item in value])
        else:
            rtnval = str(value)

        return rtnval

    def _perform_variable_resolution(self, var_desc: AppVarDesc):
        """
            To resolve the variable, we get its value and then store the result into the context
            if we have a path for the variable.
        """

        # If the variable has not been resolved, get its value to force it
        # to be loaded into the cache.  
        vval = self.get_variable_value(var_desc)
        
        # If the variable has a designated context location, store the variable
        if var_desc.context_path is not None:
            self._context.insert(var_desc.context_path, vval)

        return