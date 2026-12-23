// Saved data never enters the animation load chain. The main panel resolves the
// optional helper by its soft class path only on first use or an explicit change.
// A helper is constructed for one synchronous request, never added to the viewport.
namespace Disk {
static const FName Failed(TEXT("bSPWriteError")), Ready(TEXT("bSPRestored")), Changed(TEXT("bSPChanged")),
    Writing(TEXT("bSPWriting")), Offset(TEXT("SPOffset")), Last(TEXT("SPLastOffset")), Saved(TEXT("SavedOffset"));
void Attach(UWidgetBlueprint* BP){
    for(FName Key:{Ready,Changed})AddVariable(BP,Key);
    FEdGraphPinType Vec;Vec.PinCategory=UEdGraphSchema_K2::PC_Struct;Vec.PinSubCategoryObject=TBaseStructure<FVector2D>::Get();
    FBlueprintEditorUtils::AddMemberVariable(BP,Last,Vec);
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
    {
        auto* Entry=SPFunction(BP,TEXT("SPDisk"));FPanelGraph G(Entry->GetGraph());
        auto* Start=G.Set(Entry->FindPinChecked(UEdGraphSchema_K2::PN_Then),Failed,0,0,nullptr,TEXT("true"));
        auto* Path=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("MakeSoftClassPath"),0,2);
        G.Default(Path,TEXT("PathString"),*(SPSettings().Helper()+TEXT(".WBP_SPDisk_C")));
        auto* Soft=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassPathToSoftClassRef"),1,2);
        G.Link(Path->GetReturnValuePin(),Soft->FindPinChecked(TEXT("SoftClassPath")));
        auto* Load=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("LoadClassAsset_Blocking"),2,0);
        G.Link(Soft->GetReturnValuePin(),Load->FindPinChecked(TEXT("AssetClass")));
        auto* Casted=G.AsWidgetClass(G.Run(Start,Load),Load->GetReturnValuePin(),3,0);
        auto* Make=G.Call(UWidgetBlueprintLibrary::StaticClass(),TEXT("Create"),5,0);
        auto* Player=G.Call(UWidget::StaticClass(),TEXT("GetOwningPlayer"),4,1);
        G.Link(Casted->GetCastResultPin(),Make->FindPinChecked(TEXT("WidgetType")));
        G.Link(Player->GetReturnValuePin(),Make->FindPinChecked(TEXT("OwningPlayer")));
        G.Run(Casted->GetValidCastPin(),Make);
    }
    {
        auto* Entry=SPFunction(BP,TEXT("SPRestore"));FPanelGraph G(Entry->GetGraph());
        auto* Once=G.Branch(Entry->FindPinChecked(UEdGraphSchema_K2::PN_Then),G.Get(Ready,0,1),1,0);
        auto* Flow=G.Set(Once->GetElsePin(),Ready,2,0,nullptr,TEXT("true"));
        Flow=G.Set(Flow,TEXT("SPRefresh"),3,0,nullptr,TEXT("true"));
        auto* Exists=G.Call(UGameplayStatics::StaticClass(),TEXT("DoesSaveGameExist"),4,0);
        G.Default(Exists,TEXT("SlotName"),*SPSettings().SaveSlot());
        auto* Found=G.Branch(G.Run(Flow,Exists),Exists->GetReturnValuePin(),5,0);
        Flow=G.Invoke(Found->GetThenPin(),TEXT("SPDisk"),6,0);
        G.Set(Flow,Last,7,0,G.Get(Offset,7,1));
    }
    {
        auto* Entry=SPFunction(BP,TEXT("SPCommit"));FPanelGraph G(Entry->GetGraph());
        auto* Moved=G.Math(TEXT("NotEqual_Vector2DVector2D"),G.Get(Offset,1,1),2,1,G.Get(Last,1,2));
        auto* Still=G.Math(TEXT("Not_PreBool"),G.Get(TEXT("bIsMovingPanel"),1,3),2,3);
        auto* Needs=G.Math(TEXT("BooleanOR"),G.Get(Changed,3,1),4,1,G.Math(TEXT("BooleanAND"),Moved,3,2,Still));
        auto* Dirty=G.Branch(Entry->FindPinChecked(UEdGraphSchema_K2::PN_Then),G.Math(TEXT("BooleanAND"),G.Get(Ready,4,2),5,1,Needs),6,0);
        // Keep the displayed weight live, but persist once when capture ends.
        auto* Commit=Dirty->GetThenPin();
        int32 BlockY=4;
        for(const auto& M:SPSettings().MorphControls)if(M.Mode!=TEXT("FOLLOW")){
            Commit=G.Branch(Commit,G.Get(M.Holding(),5,BlockY),6,BlockY)->GetElsePin();
            BlockY+=2;
        }
        auto* Flow=G.Set(Commit,Changed,7,0,nullptr,TEXT("false"));
        Flow=G.Set(Flow,Last,8,0,G.Get(Offset,8,1));
        Flow=G.Set(Flow,Writing,9,0,nullptr,TEXT("true"));
        Flow=G.Invoke(Flow,TEXT("SPDisk"),10,0);
        G.Set(Flow,Writing,11,0,nullptr,TEXT("false"));
    }
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}
bool Compile(UBlueprint* BP){
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
    FKismetEditorUtilities::CompileBlueprint(BP,EBlueprintCompileOptions::SkipGarbageCollection);
    return BP->Status!=BS_Error && BP->GeneratedClass && SPF::Save(BP);
}
bool Build(UClass* PanelClass){
    const auto& S=SPSettings();
    auto* Options=FKismetEditorUtilities::CreateBlueprint(USaveGame::StaticClass(),CreatePackage(*S.Options()),TEXT("BP_SPOptions"),
        BPTYPE_Normal,UBlueprint::StaticClass(),UBlueprintGeneratedClass::StaticClass(),TEXT("SPForge"));
    if(!Options)return false;
    FAssetRegistryModule::AssetCreated(Options);
    FEdGraphPinType Flag;Flag.PinCategory=UEdGraphSchema_K2::PC_Boolean;
    FEdGraphPinType Vec;Vec.PinCategory=UEdGraphSchema_K2::PC_Struct;Vec.PinSubCategoryObject=TBaseStructure<FVector2D>::Get();
    FEdGraphPinType Number;Number.PinCategory=UEdGraphSchema_K2::PC_Int;
    FEdGraphPinType Float;Float.PinCategory=UEdGraphSchema_K2::PC_Real;Float.PinSubCategory=UEdGraphSchema_K2::PC_Float;
    for(const auto& C:S.Controls)if(!FBlueprintEditorUtils::AddMemberVariable(Options,C.SaveField,C.Indexed()?Number:Flag))return false;
    for(const auto& M:S.MorphControls){
        if(M.Mode!=TEXT("FOLLOW") &&
           (!FBlueprintEditorUtils::AddMemberVariable(Options,M.ValueSave,Float)||
            !FBlueprintEditorUtils::AddMemberVariable(Options,M.SpeedSave,Float)||
            !FBlueprintEditorUtils::AddMemberVariable(Options,M.PlayingSave,Flag)))return false;
    }
    if(!FBlueprintEditorUtils::AddMemberVariable(Options,Saved,Vec)||!Compile(Options))return false;
    UClass* Data=Options->GeneratedClass.Get();
    auto* Helper=CastChecked<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(UUserWidget::StaticClass(),CreatePackage(*S.Helper()),
        TEXT("WBP_SPDisk"),BPTYPE_Normal,UWidgetBlueprint::StaticClass(),UWidgetBlueprintGeneratedClass::StaticClass(),TEXT("SPForge")));
    FAssetRegistryModule::AssetCreated(Helper);
    auto* Graph=FBlueprintEditorUtils::FindEventGraph(Helper);
    if(!Graph)return false;
    const auto Original=Graph->Nodes;for(UEdGraphNode* Node:Original)Graph->RemoveNode(Node);
    FPanelGraph G(Graph);
    auto* Event=G.Event(TEXT("OnInitialized"),0);
    auto* Find=G.Call(UWidgetBlueprintLibrary::StaticClass(),TEXT("GetAllWidgetsOfClass"),1,0);
    GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Find->FindPinChecked(TEXT("WidgetClass")),PanelClass);
    G.Default(Find,TEXT("TopLevelOnly"),TEXT("true"));auto* Panels=Find->FindPinChecked(TEXT("FoundWidgets"));
    auto* Single=G.Branch(G.Run(Event,Find),G.Math(TEXT("EqualEqual_IntInt"),G.Array(TEXT("Array_Length"),Panels,1,2)->GetReturnValuePin(),2,2,nullptr,TEXT("1")),3,0);
    auto* UI=G.At(Panels,nullptr,4,2);
    auto* Operation=G.Branch(Single->GetThenPin(),G.Read(UI,PanelClass,Writing,5,2),6,0);
    auto* Load=G.Call(UGameplayStatics::StaticClass(),TEXT("LoadGameFromSlot"),7,4);
    G.Default(Load,TEXT("SlotName"),*S.SaveSlot());
    auto* Read=G.AsMesh(G.Run(Operation->GetElsePin(),Load),Load->GetReturnValuePin(),8,4,Data);
    auto* Create=G.Call(UGameplayStatics::StaticClass(),TEXT("CreateSaveGameObject"),7,0);
    GetDefault<UEdGraphSchema_K2>()->TrySetDefaultObject(*Create->FindPinChecked(TEXT("SaveGameClass")),Data);
    auto* Write=G.AsMesh(G.Run(Operation->GetThenPin(),Create),Create->GetReturnValuePin(),8,0,Data);
    auto* A=Read->GetValidCastPin();auto* B=Write->GetValidCastPin(); int X=10;
    auto Transfer=[&](FName Local,FName Field){
        auto* Value=G.Read(Read->GetCastResultPin(),Data,Field,X,5);
        const auto* Control=S.Controls.FindByPredicate([&](const auto& C){return C.SaveField==Field;});
        if(Control && Control->Outfit()){
            auto* Limit=G.Call(UKismetMathLibrary::StaticClass(),TEXT("Clamp"),X,6);
            G.Link(Value,Limit->FindPinChecked(TEXT("Value")));G.Default(Limit,TEXT("Min"),TEXT("0"));
            G.Default(Limit,TEXT("Max"),*FString::FromInt(Control->Count()-1));Value=Limit->GetReturnValuePin();
        }
        if(const auto* Morph=S.MorphControls.FindByPredicate([&](const auto& M){return M.ValueSave==Field||M.SpeedSave==Field;})){
            auto* Limit=G.Call(UKismetMathLibrary::StaticClass(),TEXT("FClamp"),X,7);
            G.Link(Value,Limit->FindPinChecked(TEXT("Value")));
            G.Default(Limit,TEXT("Min"),Morph->SpeedSave==Field?TEXT("0.1"):TEXT("0"));
            G.Default(Limit,TEXT("Max"),Morph->SpeedSave==Field?TEXT("2"):TEXT("1"));Value=Limit->GetReturnValuePin();
        }
        A=G.External(A,UI,PanelClass,Local,Value,X,4);
        B=G.External(B,Write->GetCastResultPin(),Data,Field,G.Read(UI,PanelClass,Local,X,1),X,0);++X;
    };
    Transfer(Offset,Saved);for(const auto& C:S.Controls)Transfer(C.Hidden,C.SaveField);
    for(const auto& M:S.MorphControls)if(M.Mode!=TEXT("FOLLOW")){
        Transfer(M.ValueState,M.ValueSave);Transfer(M.SpeedState,M.SpeedSave);Transfer(M.PlayingState,M.PlayingSave);
    }
    G.External(A,UI,PanelClass,Failed,nullptr,X+1,4,TEXT("false"));
    auto* Save=G.Call(UGameplayStatics::StaticClass(),TEXT("SaveGameToSlot"),X+1,0);
    G.Link(Write->GetCastResultPin(),Save->FindPinChecked(TEXT("SaveGameObject")));G.Default(Save,TEXT("SlotName"),*S.SaveSlot());
    G.External(G.Run(B,Save),UI,PanelClass,Failed,G.Math(TEXT("Not_PreBool"),Save->GetReturnValuePin(),X+2,1),X+3,0);
    return Compile(Helper) && Helper->GeneratedClass->IsFunctionImplementedInScript(TEXT("OnInitialized"));
}
}


