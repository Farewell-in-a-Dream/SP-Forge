UK2Node_FunctionEntry* SPFunction(UBlueprint* BP,FName Name){
    auto* Graph=FBlueprintEditorUtils::CreateNewGraph(BP,Name,UEdGraph::StaticClass(),UEdGraphSchema_K2::StaticClass());
    FBlueprintEditorUtils::AddFunctionGraph(BP,Graph,true,static_cast<UFunction*>(nullptr));
    TArray<UK2Node_FunctionEntry*> Nodes;Graph->GetNodesOfClass(Nodes);check(Nodes.Num()==1);return Nodes[0];
}
void InstallPanelBounds(UWidgetBlueprint* BP){
    {
        auto* Entry=SPFunction(BP,TEXT("SPFitPanel"));FPanelGraph G(Entry->GetGraph());
        auto* Border=G.Get(Panel,0,2);
        auto* Open=G.Call(UWidget::StaticClass(),TEXT("IsVisible"),1,1,Border);
        auto* Enabled=G.Branch(Entry->FindPinChecked(UEdGraphSchema_K2::PN_Then),Open->GetReturnValuePin(),2,0);
        auto* Size=G.Call(UWidget::StaticClass(),TEXT("GetDesiredSize"),3,3,Border);
        auto Split=[&](UEdGraphPin* V,int Y){auto* N=G.Call(UKismetMathLibrary::StaticClass(),TEXT("BreakVector2D"),4,Y);G.Link(V,N->FindPinChecked(TEXT("InVec")));return N;};
        auto* V=Split(G.Get(TEXT("SPLocalSize"),3,2),2);auto* Box=Split(Size->GetReturnValuePin(),3);auto* P=Split(G.Get(TEXT("SPOffset"),3,4),4);
        auto* Ready=G.Branch(Enabled->GetThenPin(),G.Math(TEXT("BooleanAND"),G.Math(TEXT("Greater_DoubleDouble"),V->FindPinChecked(TEXT("X")),5,0,nullptr,TEXT("1")),6,0,G.Math(TEXT("Greater_DoubleDouble"),Box->FindPinChecked(TEXT("Y")),5,1,nullptr,TEXT("1"))),7,0);
        auto* Out=G.Call(UKismetMathLibrary::StaticClass(),TEXT("MakeVector2D"),12,3);
        for(auto Axis:{TEXT("X"),TEXT("Y")}){
            bool Horizontal=*Axis=='X';int Y=Horizontal?3:5;
            auto* Range=G.Math(TEXT("Subtract_DoubleDouble"),V->FindPinChecked(Axis),6,Y,Box->FindPinChecked(Axis));
            auto* Half=Horizontal?nullptr:G.Math(TEXT("Multiply_DoubleDouble"),Range,7,Y,nullptr,TEXT("0.5"));
            auto* Lower=Horizontal?G.Math(TEXT("Subtract_DoubleDouble"),G.Math(TEXT("Multiply_DoubleDouble"),Range,7,Y+1,nullptr,TEXT("-1.0")),8,Y,nullptr,TEXT("-36.0")):
                G.Math(TEXT("Multiply_DoubleDouble"),Half,8,Y,nullptr,TEXT("-1"));
            auto* Clamp=G.Call(UKismetMathLibrary::StaticClass(),TEXT("FClamp"),10,Y);
            G.Link(P->FindPinChecked(Axis),Clamp->FindPinChecked(TEXT("Value")));G.Link(Lower,Clamp->FindPinChecked(TEXT("Min")));
            // On a viewport smaller than the panel keep its top left corner accessible.
            auto* Maximum=Horizontal?G.Math(TEXT("FMax"),Lower,9,Y+1,nullptr,TEXT("36.0")):G.Math(TEXT("FMax"),Lower,9,Y+1,Half);
            G.Link(Maximum,Clamp->FindPinChecked(TEXT("Max")));
            G.Link(Clamp->GetReturnValuePin(),Out->FindPinChecked(Axis));
        }
        auto* Apply=G.Branch(Ready->GetThenPin(),G.Math(TEXT("NotEqual_Vector2DVector2D"),Out->GetReturnValuePin(),12,1,G.Get(TEXT("SPOffset"),11,1)),13,0);
        auto* Store=G.Set(Apply->GetThenPin(),TEXT("SPOffset"),14,0,Out->GetReturnValuePin());
        auto* Move=G.Call(UWidget::StaticClass(),TEXT("SetRenderTranslation"),15,0,Border);
        G.Link(G.Get(TEXT("SPOffset"),14,1),Move->FindPinChecked(TEXT("Translation")));G.Run(Store,Move);
    }
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}
