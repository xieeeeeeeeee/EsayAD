procedure OpenAssistant;
begin
  if FileExists('E:\LCSC-AD24-Assistant\EsayAD.exe') then
    RunApplication('"E:\LCSC-AD24-Assistant\EsayAD.exe"')
  else
    RunApplication('"E:\LCSC-AD24-Assistant\dist\EsayAD.exe"');
end;
